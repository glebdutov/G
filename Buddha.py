import asyncio
import logging
from typing import Optional, Dict
from datetime import datetime

# Основные библиотеки
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardRemove
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

# Для работы с GigaChat API
from gigachat import GigaChat
from gigachat.models import Chat, Messages, MessagesRole

# Конфигурация (вынесите в config.py или .env файл)
BOT_TOKEN = "8531711781:AAEpsVFDDYhcH5ny5nq0lNBIvH7dFQbeM4A"
GIGACHAT_API_KEY = "MDE5YmIxMTAtZDBhNi03NmZhLTk3NzQtYzBmYjVhYTY2ODdkOjJmNDM4NTUwLThjOWMtNGQzMy1hOWJhLTk4YzA5MDZmOWQxNA=="  # Base64 ключ или логин:пароль

# Лимиты по умолчанию
DEFAULT_QUESTIONS_LIMIT = 500
DEFAULT_IMAGES_LIMIT = 50

# Инициализация
logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# Инициализация GigaChat БЕЗ проверки SSL-сертификата[citation:1][citation:4]
giga = GigaChat(
    credentials=GIGACHAT_API_KEY,
    verify_ssl_certs=False,  # Ключевой параметр для отключения проверки[citation:4]
    model="GigaChat"
)

# === Хранилище данных (для примера в памяти, в продакшене используйте БД) ===
# user_id: {"questions_used": 0, "images_used": 0, "chat_history": []}
user_data_store = {}
# group_id: {"quiet_mode": False}
group_settings_store = {}
# ===========================================================================

# === Клавиатуры ===
def get_main_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура для главного меню"""
    keyboard = [
        [InlineKeyboardButton(text="🎨 Создать изображение", callback_data="generate_image")],
        [InlineKeyboardButton(text="📊 Моя статистика", callback_data="my_stats")],
        [InlineKeyboardButton(text="➕ Пригласить в группу", url=f"https://t.me/{"Redrussi"}?startgroup=true")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def get_forget_keyboard(session_id: str) -> InlineKeyboardMarkup:
    """Кнопка 'Забыть разговор' под каждым ответом[citation:2][citation:5]"""
    keyboard = [
        [InlineKeyboardButton(text="🗑️ Забыть разговор", callback_data=f"forget_{session_id}")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

# === Обработчики команд ===
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    # Инициализация данных пользователя
    if user_id not in user_data_store:
        user_data_store[user_id] = {
            "questions_used": 0,
            "images_used": 0,
            "chat_history": [],
            "current_session": str(user_id) + "_" + datetime.now().strftime("%Y%m%d_%H%M%S")
        }
    
    welcome_text = (
        "🤖 Добро пожаловать в *RedRu* — вашу русскоязычную нейросеть!\n\n"
        "Доступно вопросов: *{questions_left}/500*\n"
        "Доступно изображений: *{images_left}/50*\n\n"
        "Выберите действие:"
    ).format(
        questions_left=DEFAULT_QUESTIONS_LIMIT - user_data_store[user_id]["questions_used"],
        images_left=DEFAULT_IMAGES_LIMIT - user_data_store[user_id]["images_used"]
    )
    
    await message.answer(
        welcome_text,
        parse_mode="Markdown",
        reply_markup=get_main_keyboard()
    )

@dp.message(Command("mode"))
async def cmd_mode(message: types.Message):
    """Переключение режимов в группе (только для администраторов)"""
    chat_id = message.chat.id
    user_id = message.from_user.id
    
    # Проверка прав администратора
    chat_member = await bot.get_chat_member(chat_id, user_id)
    if chat_member.status not in ["creator", "administrator"]:
        await message.answer("❌ Эта команда только для администраторов.")
        return
    
    if chat_id not in group_settings_store:
        group_settings_store[chat_id] = {"quiet_mode": False}
    
    current_mode = group_settings_store[chat_id]["quiet_mode"]
    # Создаем клавиатуру для выбора режима
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔇 Тихий режим", callback_data=f"setmode_{chat_id}_quiet"),
            InlineKeyboardButton(text="🔊 Громкий режим", callback_data=f"setmode_{chat_id}_loud")
        ]
    ])
    
    mode_description = (
        "🔇 *Тихий режим*: сообщения бота удаляются, уведомлений нет.\n"
        "🔊 *Громкий режим*: сообщения остаются, приходят уведомления.\n\n"
        f"Текущий режим: {'🔇 Тихий' if current_mode else '🔊 Громкий'}"
    )
    
    await message.answer(mode_description, parse_mode="Markdown", reply_markup=keyboard)

# === Основной обработчик текстовых сообщений ===
@dp.message(F.text)
async def handle_text(message: types.Message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    is_group = message.chat.type in ["group", "supergroup"]
    
    # 1. Проверяем лимиты
    if user_id not in user_data_store:
        user_data_store[user_id] = {
            "questions_used": 0,
            "images_used": 0,
            "chat_history": [],
            "current_session": str(user_id) + "_" + datetime.now().strftime("%Y%m%d_%H%M%S")
        }
    
    user_data = user_data_store[user_id]
    if user_data["questions_used"] >= DEFAULT_QUESTIONS_LIMIT:
        await message.answer("❌ Лимит вопросов исчерпан.")
        return
    
    # 2. В групповом чате проверяем режим и упоминание бота
    if is_group:
        # Проверяем, обращаются ли к боту (упоминание или ответ на его сообщение)
        if f"@{await bot.get_me()}" not in message.text and not message.reply_to_message:
            return  # Игнорируем сообщения не боту
        
        # Получаем настройки группы
        group_settings = group_settings_store.get(chat_id, {"quiet_mode": False})
        is_quiet_mode = group_settings["quiet_mode"]
        
        # В тихом режиме удаляем сообщение пользователя
        if is_quiet_mode:
            try:
                await message.delete()
            except:
                pass  # Если нет прав на удаление
    else:
        is_quiet_mode = False
    
    # 3. Показываем статус "RedRu думает..."
    # В тихом режиме отправляем временное сообщение, которое потом удалим
    # В обычном режиме отправляем обычное сообщение
    if is_quiet_mode:
        thinking_msg = await message.answer("⏳ *RedRu* сейчас думает...", parse_mode="Markdown")
    else:
        thinking_msg = await message.reply("⏳ *RedRu* сейчас думает...", parse_mode="Markdown")
    
    # 4. Готовим контекст для GigaChat[citation:3]
    chat_history = user_data["chat_history"][-10:]  # Берем последние 10 сообщений
    messages = []
    
    # Добавляем историю
    for hist_msg in chat_history:
        messages.append(Messages(
            role=MessagesRole.USER if hist_msg["is_user"] else MessagesRole.ASSISTANT,
            content=hist_msg["content"]
        ))
    
    # Добавляем текущий запрос
    messages.append(Messages(role=MessagesRole.USER, content=message.text))
    
    # 5. Отправляем запрос к GigaChat
    try:
        response = giga.chat(Chat(messages=messages))
        answer = response.choices[0].message.content
        
        # 6. Обновляем историю и лимиты
        user_data["chat_history"].append({"is_user": True, "content": message.text})
        user_data["chat_history"].append({"is_user": False, "content": answer})
        user_data["questions_used"] += 1
        
        # 7. Удаляем сообщение "думает" и отправляем ответ
        await thinking_msg.delete()
        
        # Генерируем уникальный идентификатор сессии для кнопки "Забыть"
        session_id = user_data["current_session"]
        
        if is_quiet_mode:
            # В тихом режиме отправляем ответ только отправителю
            await bot.send_message(
                user_id,  # Личное сообщение
                f"*RedRu:* {answer}",
                parse_mode="Markdown",
                reply_markup=get_forget_keyboard(session_id)
            )
        else:
            # В обычном режиме отвечаем в чат
            await message.reply(
                f"*RedRu:* {answer}",
                parse_mode="Markdown",
                reply_markup=get_forget_keyboard(session_id)
            )
            
    except Exception as e:
        logging.error(f"Ошибка GigaChat: {e}")
        await thinking_msg.delete()
        error_msg = await message.answer("❌ Произошла ошибка. Попробуйте позже.")
        await asyncio.sleep(5)
        await error_msg.delete()

# === Обработчик нажатий на Inline-кнопки[citation:2][citation:5] ===
@dp.callback_query(F.data.startswith("forget_"))
async def handle_forget(callback: types.CallbackQuery):
    """Обработка кнопки 'Забыть разговор'"""
    user_id = callback.from_user.id
    session_id = callback.data.replace("forget_", "")
    
    if user_id in user_data_store:
        # Очищаем историю только для текущей сессии
        user_data_store[user_id]["chat_history"] = []
        user_data_store[user_id]["current_session"] = str(user_id) + "_" + datetime.now().strftime("%Y%m%d_%H%M%S")
        
        await callback.answer("✅ История диалога очищена!", show_alert=True)
        
        # Удаляем кнопку из сообщения
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except:
            pass
    else:
        await callback.answer("❌ Сессия не найдена", show_alert=True)

@dp.callback_query(F.data.startswith("setmode_"))
async def handle_setmode(callback: types.CallbackQuery):
    """Обработка переключения режимов в группе"""
    _, chat_id_str, mode = callback.data.split("_")
    chat_id = int(chat_id_str)
    
    if chat_id not in group_settings_store:
        group_settings_store[chat_id] = {"quiet_mode": False}
    
    group_settings_store[chat_id]["quiet_mode"] = (mode == "quiet")
    
    mode_text = "🔇 Тихий режим" if mode == "quiet" else "🔊 Громкий режим"
    await callback.answer(f"Установлен {mode_text}!")
    
    # Обновляем сообщение с кнопками
    try:
        await callback.message.edit_text(
            f"✅ Режим обновлен!\n\nТекущий режим: {mode_text}",
            reply_markup=None
        )
    except:
        pass

# === Запуск бота ===
async def main():
    logging.info("Запуск RedRuUserBot...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())