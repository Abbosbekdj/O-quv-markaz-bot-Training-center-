from datetime import date
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from config import ACADEMY_NAME

MONEY_FORMAT = "#,##0"


def excel_filename(prefix: str) -> str:
    """Masalan: Oquvchilar_2026-12-07.xlsx (faqat lotin harflari va raqamlar)."""
    return f"{prefix}_{date.today().isoformat()}.xlsx"


def _title(text: str) -> str:
    return f"{ACADEMY_NAME} — {text}".upper()


def create_excel_report(
    title: str,
    headers: list,
    rows: list,
    sheet_name: str,
    money_columns: tuple = (),
):
    """
    Ustun sarlavhalari, rangli sarlavha, muzlatilgan qator va filtrli
    Excel fayl tayyorlaydi. money_columns: pul formatida ko'rsatiladigan
    ustunlar (1 dan boshlab).
    """
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet_name

    # Hisobot sarlavhasi
    worksheet.merge_cells(
        start_row=1,
        start_column=1,
        end_row=1,
        end_column=len(headers)
    )

    title_cell = worksheet.cell(row=1, column=1)
    title_cell.value = title
    title_cell.font = Font(name="Arial", size=16, bold=True, color="FFFFFF")
    title_cell.fill = PatternFill(fill_type="solid", fgColor="263A5B")
    title_cell.alignment = Alignment(horizontal="center", vertical="center")

    worksheet.row_dimensions[1].height = 35

    # Ustun sarlavhalari
    for column, header in enumerate(headers, start=1):
        cell = worksheet.cell(row=3, column=column, value=header)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill(fill_type="solid", fgColor="4472C4")
        cell.alignment = Alignment(
            horizontal="center", vertical="center", wrap_text=True
        )

    # Ma'lumotlar
    for row_data in rows:
        worksheet.append(row_data)

    thin_border = Border(bottom=Side(style="thin", color="D9E2F3"))

    for row in worksheet.iter_rows(min_row=4, max_row=worksheet.max_row):
        for cell in row:
            cell.border = thin_border
            cell.alignment = Alignment(vertical="center", wrap_text=True)

    for column in money_columns:
        for row in range(4, worksheet.max_row + 1):
            worksheet.cell(row=row, column=column).number_format = MONEY_FORMAT

    # Ustun kengligini avtomatik sozlash
    for column in range(1, len(headers) + 1):
        column_letter = get_column_letter(column)
        max_length = len(str(headers[column - 1]))

        for row in range(4, worksheet.max_row + 1):
            value = worksheet.cell(row=row, column=column).value

            if value is not None:
                max_length = max(max_length, len(str(value)))

        worksheet.column_dimensions[column_letter].width = min(
            max(max_length + 4, 15), 40
        )

    worksheet.freeze_panes = "A4"
    worksheet.auto_filter.ref = (
        f"A3:{get_column_letter(len(headers))}{max(worksheet.max_row, 3)}"
    )

    output = BytesIO()
    workbook.save(output)
    output.seek(0)

    return output.getvalue()


def create_students_excel(rows):
    return create_excel_report(
        title=_title("O'QUVCHILAR HISOBOTI"),
        sheet_name="O'quvchilar",
        headers=[
            "№", "F.I.Sh.", "Telefon", "Yo'nalish", "Kurs", "Guruh",
            "Boshlangan sana", "Holati", "To'langan oylar",
            "Muddati o'tgan qarz (so'm)"
        ],
        rows=rows,
        money_columns=(10,)
    )


def create_payments_excel(rows):
    return create_excel_report(
        title=_title("TO'LOVLAR HISOBOTI"),
        sheet_name="To'lovlar",
        headers=[
            "№", "O'quvchi", "Telefon", "Yo'nalish", "Kurs", "To'lov oyi",
            "Summa (so'm)", "Muddati", "Holati", "To'langan sana", "Usul"
        ],
        rows=rows,
        money_columns=(7,)
    )


def create_groups_excel(rows):
    return create_excel_report(
        title=_title("GURUHLAR HISOBOTI"),
        sheet_name="Guruhlar",
        headers=[
            "№", "Guruh nomi", "Yo'nalish", "Kurs", "Dars jadvali",
            "O'qituvchi", "O'quvchilar soni", "Sig'im", "Holati"
        ],
        rows=rows
    )


def create_debtors_excel(rows):
    return create_excel_report(
        title=_title("QARZDORLAR RO'YXATI"),
        sheet_name="Qarzdorlar",
        headers=[
            "№", "O'quvchi", "Telefon", "Yo'nalish", "Kurs", "To'lov oyi",
            "Summa (so'm)", "Muddati", "Kechikish (kun)"
        ],
        rows=rows,
        money_columns=(7,)
    )