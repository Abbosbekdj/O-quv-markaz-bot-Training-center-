import re

MAX_QUESTION_LENGTH = 1000
MAX_OPTION_LENGTH = 300

OPTION_RE = re.compile(r"^\s*([A-Da-d])\s*[\)\.\:]\s*(.*\S)\s*$")
ANSWER_RE = re.compile(
    r"^\s*(?:javob|to['’‘`ʻ]?g['’‘`ʻ]?ri(?:\s+javob)?|answer|j)\s*[:\-=]\s*([A-Da-d])\s*[\)\.]?\s*$",
    re.IGNORECASE
)

FORMAT_HELP = (
    "Savol matni?\n"
    "A) birinchi variant\n"
    "B) ikkinchi variant\n"
    "C) uchinchi variant\n"
    "D) to'rtinchi variant\n"
    "Javob: B\n"
    "\n"
    "Keyingi savol matni?\n"
    "A) ...\n"
    "B) ...\n"
    "C) ...\n"
    "D) ...\n"
    "Javob: A"
)


def validate_question(question: str, options: dict, correct: str):
    """Savol xato bo'lsa, sababini (matn) qaytaradi, to'g'ri bo'lsa None."""
    if not question:
        return "savol matni bo'sh"

    if len(question) > MAX_QUESTION_LENGTH:
        return f"savol {MAX_QUESTION_LENGTH} belgidan oshmasligi kerak"

    for letter in "ABCD":
        value = options.get(letter, "")

        if not value:
            return f"{letter} varianti yo'q"

        if len(value) > MAX_OPTION_LENGTH:
            return f"{letter} varianti {MAX_OPTION_LENGTH} belgidan oshmasligi kerak"

    normalized = [options[letter].casefold() for letter in "ABCD"]

    if len(set(normalized)) < 4:
        return "variantlar bir-biridan farq qilishi kerak"

    if correct not in "ABCD" or not correct:
        return "to'g'ri javob ko'rsatilmagan"

    return None


def parse_questions(text: str):
    """
    Matndan savollarni ajratadi. Qaytaradi: (savollar, xatolar).
    Savollar bo'sh qator bilan ajratiladi. Har bir savol:
    savol matni (bir necha qator bo'lishi mumkin), A-D variantlari va
    «Javob: X» qatori.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    blocks = [b for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]

    questions = []
    errors = []

    for number, block in enumerate(blocks, start=1):
        question_lines = []
        options = {}
        correct = None
        last_option = None
        problem = None

        for line in block.split("\n"):
            if not line.strip():
                continue

            answer = ANSWER_RE.match(line)

            if answer:
                correct = answer.group(1).upper()
                last_option = None
                continue

            option = OPTION_RE.match(line)

            if option:
                letter = option.group(1).upper()

                if letter in options:
                    problem = f"{letter} varianti ikki marta yozilgan"
                    break

                options[letter] = option.group(2).strip()
                last_option = letter
                continue

            # Variantdan keyin davom etgan qator: shu variantga qo'shiladi
            if last_option and options:
                options[last_option] += " " + line.strip()
            else:
                question_lines.append(line.strip())

        question = " ".join(question_lines).strip()

        if problem is None:
            problem = validate_question(question, options, correct or "")

        if problem:
            preview = (question or block.strip().split("\n")[0])[:40]
            errors.append(f"{number}-savol («{preview}»): {problem}")
            continue

        questions.append({
            "question": question,
            "options": {letter: options[letter] for letter in "ABCD"},
            "correct": correct,
        })

    return questions, errors