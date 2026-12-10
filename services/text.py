from html import escape

from aiogram.types import Message


def esc(value) -> str:
    """Matnni Telegram HTML uchun xavfsiz qiladi (<, >, & belgilari)."""
    return escape(str(value if value is not None else ""), quote=False)


# Telegram xabar limiti 4096 belgi; zaxira bilan
MAX_MESSAGE_LENGTH = 3800


def split_text(text: str, limit: int = MAX_MESSAGE_LENGTH) -> list[str]:
    """
    Uzun matnni limitdan oshmaydigan bo'laklarga ajratadi.
    Imkon qadar bo'sh qator (blok chegarasi) bo'yicha bo'ladi.
    """
    chunks = []
    current = ""

    for block in text.split("\n\n"):
        candidate = f"{current}\n\n{block}" if current else block

        if len(candidate) <= limit:
            current = candidate
            continue

        if current:
            chunks.append(current)
            current = ""

        # Bitta blokning o'zi limitdan uzun bo'lsa, qattiq bo'lamiz
        while len(block) > limit:
            chunks.append(block[:limit])
            block = block[limit:]

        current = block

    if current:
        chunks.append(current)

    return chunks


async def answer_long(message: Message, text: str, **kwargs):
    """
    Uzun matnni bir necha xabar qilib yuboradi.
    reply_markup kabi parametrlar faqat oxirgi xabarga beriladi.
    """
    chunks = split_text(text)

    for index, chunk in enumerate(chunks):
        is_last = index == len(chunks) - 1
        await message.answer(chunk, **(kwargs if is_last else {}))