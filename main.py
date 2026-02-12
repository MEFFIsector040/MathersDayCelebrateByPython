import asyncio
import random

import httpx
from aiogram.client.default import DefaultBotProperties
from bs4 import BeautifulSoup

from aiogram import Bot, Dispatcher, Router
from aiogram.filters import Command
from aiogram.types import Message

# ====== НАСТРОЙКИ ======
BOT_TOKEN = ""  # <-- вставь сюда токен бота
# Пример страницы с поздравлениями ко Дню матери
CONGRATS_URL = "https://www.pozdravok.com/pozdravleniya/prazdniki/den-materi/"

SEND_INTERVAL_SECONDS = 15  # каждые 15 секунд

# ====== ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ ======
bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode='HTML'))
dp = Dispatcher()
router = Router()
dp.include_router(router)

# сюда будем складывать id чатов, куда слать поздравления
subscribed_users: set[int] = set()

# сюда положим список поздравлений, спарсенных с сайта
congrats_list: list[str] = []
congrats_index: int = 0  # индекс текущего поздравления


async def fetch_congratulations() -> list[str]:
    """
    Загружает HTML страницы и вытаскивает текст поздравлений.
    Делает это максимально универсально:
    - сначала пытается взять все <p> в основном блоке контента
    - если не удалось — берёт все <p> на странице
    - в крайнем случае — режет весь текст страницы на блоки по пустым строкам
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(CONGRATS_URL)
        resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "lxml")

    texts: list[str] = []

    # 1) Пытаемся найти основной блок контента
    main = (
        soup.find("div", id="content")
        or soup.find("div", class_="content")
        or soup.find("div", id="main")
        or soup.find("main")
        or soup
    )

    # 2) Собираем все <p> из основного блока
    for p in main.find_all("p"):
        text = p.get_text(" ", strip=True)
        if not text:
            continue

        # Отсеиваем мусор
        if len(text) < 40:
            continue

        # Немного фильтра по ключевым словам (можно убрать, если мешает)
        lowered = text.lower()
        if not any(k in lowered for k in ["мама", "мам", "матер", "мамочка", "мамуле"]):
            continue

        texts.append(text)

    # 3) Если ничего не нашли — пробуем взять все <p> на странице
    if not texts:
        for p in soup.find_all("p"):
            text = p.get_text(" ", strip=True)
            if len(text) >= 40:
                texts.append(text)

    # 4) Если всё ещё пусто — режем общий текст страницы на блоки
    if not texts:
        full_text = soup.get_text("\n", strip=True)
        blocks = [b.strip() for b in full_text.split("\n\n") if len(b.strip()) >= 40]
        texts.extend(blocks)

    # 5) Удаляем дубли, сохраняя порядок
    unique_texts: list[str] = []
    seen = set()
    for t in texts:
        if t not in seen:
            seen.add(t)
            unique_texts.append(t)

    return unique_texts

async def init_congratulations():
    """
    Инициализация списка поздравлений:
    - загружаем с сайта -
    - перемешиваем.
    """
    global congrats_list, congrats_index
    try:
        congrats_list = await fetch_congratulations()
        random.shuffle(congrats_list)
        congrats_index = 0
        print(f"Загружено поздравлений: {len(congrats_list)}")
    except Exception as e:
        print(f"Ошибка загрузки поздравлений: {e}")
        congrats_list = []
        congrats_index = 0


async def get_next_congratulation() -> str | None:
    """Возвращает следующее поздравление без повторов, пока не покажем все."""
    global congrats_index, congrats_list

    if not congrats_list:
        await init_congratulations()

    if not congrats_list:
        return None  # вообще ничего не удалось спарсить

    text = congrats_list[congrats_index]
    congrats_index += 1

    # если дошли до конца списка — перемешиваем заново и начинаем сначала
    if congrats_index >= len(congrats_list):
        random.shuffle(congrats_list)
        congrats_index = 0

    return text


# ====== ПЕРИОДИЧЕСКАЯ РАССЫЛКА ======
async def periodic_sender():
    """
    Фоновая задача: каждые 2 минуты отправляет новое поздравление всем подписанным пользователям.
    """
    await init_congratulations()


    while True:
        if subscribed_users:
            congrats_text = await get_next_congratulation()
            if congrats_text:
                for user_id in list(subscribed_users):
                    try:
                        await bot.send_message(
                            chat_id=user_id,
                            text=f"💐 <b>Поздравляю, родная</b>\n\n{congrats_text}",
                        )
                    except Exception as e:
                        print(f"Не удалось отправить сообщение {user_id}: {e}")
        # ждём 2 минуты
        await asyncio.sleep(SEND_INTERVAL_SECONDS)


# ====== ОБРАБОТЧИКИ КОМАНД ======
@router.message(Command("start"))
async def cmd_start(message: Message):
    subscribed_users.add(message.chat.id)
    await message.answer(
        "Привет, мам, поздравляю тебя с этим прекрасным днем, и в качестве подарка! 😊\n"
        "Я создал этого бота, который присылает тебе поздравление каждые 15 секунд\n\n"
        "Чтобы остановить рассылку, напиши /stop.\n"
        "P.S. Эти поздравления написаны от чистой души"
    )


@router.message(Command("stop"))
async def cmd_stop(message: Message):
    if message.chat.id in subscribed_users:
        subscribed_users.remove(message.chat.id)
        await message.answer("Хорошо, я больше не буду отправлять поздравления 💌")
    else:
        await message.answer("Тебе и так не приходят поздравления, с праздником)")


# Дополнительно — команда для ручной проверки парсинга
@router.message(Command("test"))
async def cmd_test(message: Message):
    text = await get_next_congratulation()
    if text:
        await message.answer(f"Пример поздравления:\n\n{text}")
    else:
        await message.answer("Не удалось получить поздравление (ничего не спарсилось).")


# ====== ЗАПУСК БОТА ======
async def main():
    # запускаем фоновую задачу рассылки
    asyncio.create_task(periodic_sender())
    # запускаем поллинг
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
