import hashlib
import re
from datetime import datetime

IDEA_RE = re.compile(r"(?:Идея|идея)\s*(?:№|#|номер)?\s*(\d+)", re.IGNORECASE)
# «кк» только как отдельное слово — иначе ловит «аккуратны» и т.п.
KAPITANY_RE = re.compile(
    r"\b(?:на\s+)?кк\b|конкурс\s+капитанов|задание\s+на\s+кк",
    re.IGNORECASE,
)
URL_RE = re.compile(r"https?://[^\s<>\"']+")

# Короткая строка после «Идея N» — это название, а не условие
_TITLE_MAX_LEN = 80

# Заранее заготовленные цвета авторов; новые имена тоже получают слот
AUTHOR_COLOR_SLOTS = 18

# Известные авторы — фиксированные далёкие слоты (c0 = персиковый Никиты).
# Слоты разведены по кругу оттенков, чтобы пилюли не сливались.
AUTHOR_COLOR_FIXED = {
    "nikita karpenko-chernikov": 0,
    "никита": 0,
    "nikita": 0,
    "артем голомолзин": 3,
    "artem golomolzin": 3,
    "голомолзин": 3,
    "golomolzin": 3,
    "артем барат": 6,
    "барат": 6,
    "александр миркин": 9,
    "миркин": 9,
    "александр зинкевич": 12,
    "зинкевич": 12,
    "ilya": 15,
    "илья": 15,
    "сергей булыкин": 17,
    "sergey bulykin": 17,
    "булыкин": 17,
    "bulykin": 17,
}


def extract_urls(text: str) -> list[str]:
    return URL_RE.findall(text or "")


def parse_idea_number(text: str):
    match = IDEA_RE.search(text or "")
    return int(match.group(1)) if match else None


def parse_idea_number_input(value: str | None) -> int | None:
    """Поле формы: '8', '8(2)', '№ 8' → 8. Суффикс (2) в БД не хранится — только для отображения."""
    raw = (value or "").strip()
    if not raw:
        return None
    if raw.isdigit():
        return int(raw)
    # 8(2) / № 8 / Идея 8 — берём первое целое
    m = re.search(r"(\d+)", raw)
    if m:
        return int(m.group(1))
    raise ValueError("Номер идеи должен содержать число (например 8 или 8(2))")


def is_kapitany(text: str) -> bool:
    return bool(KAPITANY_RE.search(text or ""))


def _looks_like_title(line: str) -> bool:
    text = (line or "").strip()
    if not text or text.startswith("http"):
        return False
    if len(text) > _TITLE_MAX_LEN:
        return False
    # Длинное предложение с точкой посредине — скорее условие
    if ". " in text:
        return False
    return True


def _strip_field_label(line: str, *labels: str) -> str:
    raw = (line or "").strip()
    lower = raw.lower().replace("ё", "е")
    for label in labels:
        lab = label.lower().replace("ё", "е")
        if lower.startswith(lab):
            rest = raw[len(label) :].lstrip(" \t.:-—–")
            return rest or raw
    return raw


def _split_paste_body(text: str) -> tuple[str | None, str | None]:
    """После заголовка «Идея N» отделяет название и условие."""
    if not text or not str(text).strip():
        return None, None

    lines = [ln.strip() for ln in str(text).strip().splitlines()]
    # Пропускаем хвост до строки с номером идеи (напр. отдельная строка «Идея:»)
    start = 0
    for i, ln in enumerate(lines):
        if ln and IDEA_RE.search(ln):
            start = i
            break
    lines = lines[start:]
    while lines and not lines[0]:
        lines.pop(0)
    if not lines:
        return None, None

    title: str | None = None
    body_lines: list[str]

    first = lines[0]
    idea_match = IDEA_RE.search(first)
    if idea_match:
        after = first[idea_match.end() :].strip(" \t.:-—–")
        rest = lines[1:]
        if after and _looks_like_title(after):
            title = after
            body_lines = rest
        elif after:
            body_lines = [after, *rest]
        else:
            body_lines = rest
    else:
        body_lines = lines

    while body_lines and not body_lines[0]:
        body_lines.pop(0)

    if title is None and body_lines:
        candidate = _strip_field_label(body_lines[0], "Название", "Title")
        more = body_lines[1:]
        if _looks_like_title(candidate) and any(ln.strip() for ln in more):
            title = candidate
            body_lines = more
            while body_lines and not body_lines[0]:
                body_lines.pop(0)
        elif _looks_like_title(candidate) and not any(ln.strip() for ln in more):
            title = candidate
            body_lines = []

    if body_lines:
        body_lines[0] = _strip_field_label(body_lines[0], "Условие", "Condition")

    condition = "\n".join(body_lines).strip() or None
    return title, condition


def parse_paste(text: str) -> dict:
    """Разбор вставленного текста из Telegram."""
    from app.tags import (
        infer_tag_slugs_for_new_task,
        parse_explicit_tag_slugs,
        strip_tag_markup,
    )

    explicit_tags = parse_explicit_tag_slugs(text)
    # Убираем «Теги: …» до разбора названия/условия, чтобы не стали заголовком
    cleaned = strip_tag_markup(text) or ""

    idea_number = parse_idea_number(text)
    kapitany = is_kapitany(text)
    urls = extract_urls(text)
    title, condition = _split_paste_body(cleaned)

    if condition:
        for url in urls:
            condition = condition.replace(url, "").strip()
        condition = re.sub(r"\n{3,}", "\n\n", condition).strip() or None

    if explicit_tags:
        tag_slugs = explicit_tags
    else:
        tag_slugs = infer_tag_slugs_for_new_task(
            kapitany=kapitany,
            title=title,
            condition=condition,
            extra_text=text,
        )

    return {
        "idea_number": idea_number,
        "title": title,
        "condition": condition,
        "tag_slugs": tag_slugs,
        "sources": "\n".join(urls) if urls else None,
        "video_url": next(
            (u for u in urls if "youtube" in u or "instagram" in u or "youtu.be" in u), None
        ),
    }


def parse_datetime_local(value: str):
    if not value:
        return None
    for fmt in (
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d %H:%M",
        "%d.%m.%Y %H:%M",
        "%d.%m.%Y",
    ):
        try:
            return datetime.strptime(value.strip(), fmt)
        except ValueError:
            continue
    return None


def format_igraetsya(task):
    from app.enums import TURNIR_LABELS, ETAP_LABELS
    from app.tags import task_is_kapitanka

    if task.status != "igraetsya":
        return None
    if task_is_kapitanka(task):
        if task.turnir_year and task.etap_kk:
            return f"КК · ТЮЕ {task.turnir_year} · {ETAP_LABELS.get(task.etap_kk, task.etap_kk)}"
        return None
    if task.turnir and task.turnir_year and task.task_number:
        return (
            f"{TURNIR_LABELS.get(task.turnir, task.turnir)} {task.turnir_year} · "
            f"задача № {task.task_number}"
        )
    return None


def format_idea_label(task) -> str:
    if task.idea_number is None:
        return "Нет номера идеи"
    return f"№ {_idea_number_text(task)}"


def format_idea_title(task) -> str:
    if task.idea_number is None:
        return "Нет номера идеи"
    return f"Идея № {_idea_number_text(task)}"


def _idea_number_text(task) -> str:
    num = task.idea_number
    occ = getattr(task, "idea_occurrence", None)
    if occ is not None and occ > 1:
        return f"{num}({occ})"
    return str(num)


def idea_occurrences_map(db, tasks) -> dict[int, int]:
    """task.id → порядковый номер среди задач с тем же idea_number (1, 2, 3…)."""
    from app.models import Task

    nums = {t.idea_number for t in tasks if t is not None and t.idea_number is not None}
    if not nums:
        return {}
    rows = (
        db.query(Task.id, Task.idea_number)
        .filter(Task.idea_number.in_(nums))
        .order_by(
            Task.idea_number.asc(),
            Task.telegram_datetime.asc().nullslast(),
            Task.id.asc(),
        )
        .all()
    )
    result: dict[int, int] = {}
    counters: dict[int, int] = {}
    for tid, num in rows:
        counters[num] = counters.get(num, 0) + 1
        result[tid] = counters[num]
    return result


def attach_idea_occurrences(db, tasks) -> None:
    """Вешает task.idea_occurrence для корректного отображения 15(2)."""
    if not tasks:
        return
    seq = list(tasks) if not isinstance(tasks, list) else tasks
    occ = idea_occurrences_map(db, seq)
    for t in seq:
        if t is None:
            continue
        t.idea_occurrence = occ.get(t.id, 1) if t.idea_number is not None else None



def author_pill_class(name: str | None) -> str:
    """
    CSS-слот цвета автора: author-c0 … author-c{N-1}.
    Известные авторы — на заранее разведённых цветах; новые — в свободные слоты.
    """
    key = (name or "").strip().lower().replace("ё", "е")
    if not key:
        return "c1"

    if key in AUTHOR_COLOR_FIXED:
        return f"c{AUTHOR_COLOR_FIXED[key]}"

    # Длинные ключи первыми: «артем барат» важнее, чем «барат»
    for needle, slot in sorted(AUTHOR_COLOR_FIXED.items(), key=lambda kv: -len(kv[0])):
        if len(needle) >= 4 and needle in key:
            return f"c{slot}"

    reserved = set(AUTHOR_COLOR_FIXED.values())
    free = [i for i in range(AUTHOR_COLOR_SLOTS) if i not in reserved]
    if not free:
        free = list(range(AUTHOR_COLOR_SLOTS))
    digest = hashlib.md5(key.encode("utf-8")).hexdigest()
    return f"c{free[int(digest, 16) % len(free)]}"


def status_pill_class(status: str | None) -> str:
    known = {"tg", "vybrana", "formulirovka", "metodkom", "igraetsya", "otklonena", "archived"}
    return status if status in known else "other"
