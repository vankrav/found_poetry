import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple
import sys

# Путь к исходным данным
ROOT = Path(__file__).resolve().parent
PAPER_PATH = ROOT / "paper.txt"
POEMS_PATH = ROOT.parent / "poems.json"
DEBUG = "--debug" in sys.argv
CONSEC_WEIGHT_DEFAULT = 0.0


@dataclass
class CharToken:
    norm: str  # нормализованный символ
    raw: str   # исходный символ
    pos: int   # позиция в исходном тексте
    idx: int   # порядковый номер токена среди алфавитно-цифровых символов


@dataclass
class LineMatch:
    positions: List[int]
    gaps: int
    line_text: str
    chars_count: int
    consecutive_pairs: int


@dataclass
class PoemMatch:
    title: str
    author: str
    matched_chars: int
    consecutive_pairs: int
    total_gaps: int
    line_matches: List[Tuple[int, LineMatch]]


CHAR_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]")


def normalize_char(ch: str) -> str:
    return ch.lower().replace("ё", "е")


def tokenize_chars(text: str) -> List[CharToken]:
    tokens: List[CharToken] = []
    idx = 0
    for pos, ch in enumerate(text):
        if CHAR_RE.fullmatch(ch):
            tokens.append(CharToken(norm=normalize_char(ch), raw=ch, pos=pos, idx=idx))
            idx += 1
    return tokens


def line_to_chars(text: str) -> List[str]:
    """Возвращает список нормализованных символов (буквы/цифры), игнорируя пробелы и пунктуацию."""
    return [normalize_char(ch) for ch in text if CHAR_RE.fullmatch(ch)]


def match_line(chars: Sequence[str], paper_tokens: Sequence[CharToken], start_idx: int) -> Optional[LineMatch]:
    """Находит позиционное покрытие строки как подпоследовательности символов в paper_tokens, начиная с start_idx."""
    positions: List[int] = []
    pos = start_idx
    gaps = 0
    consecutive_pairs = 0

    for target in chars:
        while pos < len(paper_tokens) and paper_tokens[pos].norm != target:
            pos += 1
        if pos == len(paper_tokens):
            return None
        positions.append(pos)
        if len(positions) == 1:
            gaps += pos - start_idx
        else:
            gaps += pos - positions[-2] - 1
            if pos - positions[-2] == 1:
                consecutive_pairs += 1
        pos += 1

    return LineMatch(
        positions=positions,
        gaps=gaps,
        line_text="".join(chars),
        chars_count=len(chars),
        consecutive_pairs=consecutive_pairs,
    )


def choose_best(
    poems: Iterable[dict],
    paper_tokens: Sequence[CharToken],
    consecutive_weight: float,
) -> Optional[PoemMatch]:
    best: Optional[PoemMatch] = None
    processed = 0

    for poem in poems:
        text = poem.get("text") or ""
        lines_raw = [ln for ln in text.splitlines()]  # переносы строк в стихе игнорируем при поиске

        current_pos = 0
        matched_chars = 0
        total_consecutive = 0
        total_gaps = 0
        line_matches: List[Tuple[int, LineMatch]] = []

        for idx, line in enumerate(lines_raw):
            chars = line_to_chars(line)
            if not chars:
                continue
            lm = match_line(chars, paper_tokens, current_pos)
            if lm:
                matched_chars += lm.chars_count
                total_consecutive += lm.consecutive_pairs
                total_gaps += lm.gaps
                current_pos = lm.positions[-1] + 1
                line_matches.append((idx, lm))

        candidate = PoemMatch(
            title=poem.get("title", "Без названия"),
            author=poem.get("author", "Неизвестен"),
            matched_chars=matched_chars,
            consecutive_pairs=total_consecutive,
            total_gaps=total_gaps,
            line_matches=line_matches,
        )

        if DEBUG:
            print(
                f"[DEBUG] #{processed + 1}: {candidate.title} — {candidate.author} | "
                f"chars={candidate.matched_chars} consec={candidate.consecutive_pairs} gaps={candidate.total_gaps} "
                f"lines={len(candidate.line_matches)}",
                flush=True,
            )

        if best is None:
            best = candidate
        else:
            # Приоритет: близость (consecutive) с весом, затем общее число символов, затем меньшие пропуски
            best_score = (
                best.consecutive_pairs * consecutive_weight + best.matched_chars,
                best.consecutive_pairs,
                best.matched_chars,
                -best.total_gaps,
            )
            cand_score = (
                candidate.consecutive_pairs * consecutive_weight + candidate.matched_chars,
                candidate.consecutive_pairs,
                candidate.matched_chars,
                -candidate.total_gaps,
            )
            if cand_score > best_score:
                best = candidate

        processed += 1

    return best


def render_strikethrough(text: str, keep_indices: set[int], tokens: Sequence[CharToken]) -> str:
    """Возвращает текст, где неиспользованные символы (буквы/цифры) зачеркнуты маркдауном."""
    output: List[str] = []
    token_ptr = 0
    token_count = len(tokens)

    for pos, ch in enumerate(text):
        if token_ptr < token_count and tokens[token_ptr].pos == pos:
            if token_ptr in keep_indices:
                output.append(ch)
            else:
                output.append(f"~~{ch}~~")
            token_ptr += 1
        else:
            output.append(ch)
    return "".join(output)


def render_image(
    text: str,
    tokens: Sequence[CharToken],
    keep_indices: set[int],
    output_path: Path,
) -> None:
    """Сохраняет текст в PNG, зачеркивая неиспользованные буквы/цифры."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("Для вывода в PNG установите pillow: pip install pillow")
        return

    # Собираем построчно с пометками зачёркивания
    lines: List[List[tuple[str, bool]]] = []
    current: List[tuple[str, bool]] = []
    token_ptr = 0
    token_count = len(tokens)
    for pos, ch in enumerate(text):
        if ch == "\n":
            lines.append(current)
            current = []
            continue
        # По умолчанию прячем всё, кроме найденных букв/цифр (остальное закрашиваем)
        strike = True
        if token_ptr < token_count and tokens[token_ptr].pos == pos:
            strike = token_ptr not in keep_indices
            token_ptr += 1
        current.append((ch, strike))
    lines.append(current)

    # Подготовка холста
    try:
        font = ImageFont.truetype("Menlo.ttc", 16)
    except Exception:
        font = ImageFont.load_default()

    bbox = font.getbbox("Ag")
    line_height = bbox[3] - bbox[1]
    spacing = 4
    pad = 16

    def line_width(chars: List[tuple[str, bool]]) -> float:
        return sum(font.getlength(c) for c, _ in chars)

    max_width = max((line_width(l) for l in lines), default=0)
    width = int(max_width + pad * 2)
    height = int(len(lines) * (line_height + spacing) + pad * 2 - spacing)

    img = Image.new("RGB", (max(width, 1), max(height, 1)), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)

    x0 = pad
    y = pad
    background_color = (255, 255, 255)
    used_color = (0, 0, 0)
    guide_color = (230, 230, 230)

    # Линеечки под строками
    y_line = y + line_height
    for _ in lines:
        draw.line((x0, y_line + 2, width - pad, y_line + 2), fill=guide_color, width=1)
        y_line += line_height + spacing

    y = pad
    for line in lines:
        x = x0
        for ch, strike in line:
            cw = font.getlength(ch)
            if strike:
                # Прячем символ: заливаем фоном
                draw.rectangle((x, y, x + cw, y + line_height), fill=background_color)
            else:
                draw.text((x, y), ch, font=font, fill=used_color)
            x += cw
        y += line_height + spacing

    img.save(output_path)
    print(f"PNG сохранён в {output_path}")


def main() -> None:
    # Параметр важности подряд идущих букв
    consecutive_weight = CONSEC_WEIGHT_DEFAULT
    if "--consecutive-weight" in sys.argv:
        try:
            idx = sys.argv.index("--consecutive-weight")
            if idx + 1 < len(sys.argv):
                consecutive_weight = float(sys.argv[idx + 1])
        except Exception:
            consecutive_weight = CONSEC_WEIGHT_DEFAULT

    paper_text = PAPER_PATH.read_text(encoding="utf-8")
    paper_tokens = tokenize_chars(paper_text)

    poems = json.loads(POEMS_PATH.read_text(encoding="utf-8"))

    if DEBUG:
        print(f"[DEBUG] poems loaded: {len(poems)}", flush=True)
        print(f"[DEBUG] paper tokens (letters/digits): {len(paper_tokens)}", flush=True)
        print(f"[DEBUG] consecutive_weight: {consecutive_weight}", flush=True)

    best = choose_best(poems, paper_tokens, consecutive_weight)

    if not best or best.matched_chars == 0:
        print("Не удалось подобрать ни одной строки из стихотворений.")
        return

    keep_positions = {pos for _, lm in best.line_matches for pos in lm.positions}
    rendered = render_strikethrough(paper_text, keep_positions, paper_tokens)

    print(f"Стихотворение: {best.title} — {best.author}")
    print(f"Совпавших символов: {best.matched_chars}")
    print(f"Последовательных пар: {best.consecutive_pairs}")
    print(f"Суммарные пропуски слов: {best.total_gaps}")
    print("\nСовпавшие строки (в порядке стихотворения):")
    for line_idx, lm in best.line_matches:
        print(f"  [{line_idx + 1}] {lm.line_text}")

    print("\nТекст с зачеркнутыми словами:\n")
    print(rendered)

    # PNG вывод (если указан ключ --image [path])
    if "--image" in sys.argv:
        try:
            idx = sys.argv.index("--image")
            if idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("-"):
                out_path = Path(sys.argv[idx + 1])
            else:
                out_path = ROOT / "found_poetry.png"
        except Exception:
            out_path = ROOT / "found_poetry.png"
        render_image(paper_text, paper_tokens, keep_positions, out_path)


if __name__ == "__main__":
    main()

