import json
import time
import re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin

BASE = "https://www.culture.ru"
TAG_URL = f"{BASE}/literature/poems/tag-serebryanyi-vek"

# ANSI-цвета (без доп. зависимостей)
COLORS = {
    "blue": "\033[34m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "red": "\033[31m",
    "reset": "\033[0m",
}

def c(text, color):
    return f"{COLORS.get(color,'')}{text}{COLORS['reset']}"


def fetch(url):
    r = requests.get(url, timeout=15, headers={
        "User-Agent": "Mozilla/5.0 (parser)"
    })
    r.raise_for_status()
    return r.text

def parse_list_page(html):
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select(".styles_PoemCard__TEezn")
    items = []
    for card in cards:
        author = card.select_one(".styles_PoemCard__Author__nhOAy")
        first = author.contents[1].strip() if len(author.contents) > 1 else ""
        last = card.select_one(".styles_PoemCard__Surname__IKtjY")
        author_full = f"{first} {last.text.strip()}" if last else first

        link = card.select_one(".styles_PoemCard__Heading__SJxDJ")
        href = link["href"]
        title = link.select_one(".styles_PoemCard__Title__n5SV_").get_text(" ", strip=True)

        desc = link.select(".styles_PoemCard__Description__4QRRc > div")
        preview_lines = [d.get_text(" ", strip=True) for d in desc]

        tag_el = card.select_one(".styles_PoemCard__Tag__d29JR")
        tag = tag_el.text.strip() if tag_el else None

        thumb = card.select_one("img")
        thumb_src = thumb["src"] if thumb else None

        items.append({
            "title": title,
            "author": author_full,
            "tag": tag,
            "preview_lines": preview_lines,
            "detail_url": urljoin(BASE, href),
            "thumbnail": thumb_src,
        })
    return items

def parse_poem_page(html):
    soup = BeautifulSoup(html, "html.parser")
    title = soup.select_one(".styles_MainPoem__Title__nvD6h").get_text(" ", strip=True)
    author = soup.select_one(".styles_MainPoem__Author__SjIRK").get_text(" ", strip=True)
    year_el = soup.select_one(".styles_MainPoem__Year__vU7E_")
    year = year_el.get_text(" ", strip=True) if year_el else None

    body_blocks = soup.select('.styles_body__WEo9w div[data-content="text"]')
    # Соединяем строки, <br> заменяем на \n
    lines = []
    for block in body_blocks:
        text = block.decode_contents()
        text = re.sub(r"<br\s*/?>", "\n", text)
        lines.append(BeautifulSoup(text, "html.parser").get_text())
    full_text = "\n".join(lines)

    # Ссылки на соседние стихи (если нужны)
    neighbors = []
    for n in soup.select(".styles_MainPoem__NeighbourPoemLink__IzHg_"):
        neighbors.append({
            "title": n.get_text(" ", strip=True),
            "url": urljoin(BASE, n["href"])
        })

    return {
        "title": title,
        "author": author,
        "year": year,
        "text": full_text,
        "neighbors": neighbors,
    }

def crawl(pages_to_fetch=1, start_page=1, delay=1.0, verbose=True, output_file=None):
    # Если хотим продолжить с середины и есть файл — подгружаем, чтобы дописать
    all_items = []
    if output_file and start_page > 1:
        try:
            with open(output_file, "r", encoding="utf-8") as f:
                all_items = json.load(f)
            if verbose:
                print(c(f"[RESUME] Загружено {len(all_items)} записей из {output_file}", "green"), flush=True)
        except FileNotFoundError:
            if verbose:
                print(c(f"[RESUME] Файл {output_file} не найден, начинаем с нуля", "yellow"), flush=True)
    for page in range(start_page, pages_to_fetch + 1):
        url = f"{TAG_URL}?page={page}"
        if verbose:
            print(c(f"[PAGE {page}] ", "blue") + f"Загружаю список: {url}", flush=True)
        list_html = fetch(url)
        items = parse_list_page(list_html)
        if verbose:
            print(c(f"[PAGE {page}] ", "blue") + f"Найдено карточек: {len(items)}", flush=True)
        for idx, item in enumerate(items, start=1):
            detail_url = item["detail_url"]
            if verbose:
                print(
                    c(f"[PAGE {page}] ", "blue")
                    + c(f"[{idx}/{len(items)}] ", "yellow")
                    + f"Стих: {item['title']} — {detail_url}",
                    flush=True,
                )
            try:
                poem_html = fetch(detail_url)
                poem_data = parse_poem_page(poem_html)
                item.update(poem_data)  # объединяем превью и подробности
                all_items.append(item)
            except Exception as e:
                if verbose:
                    print(c(f"[PAGE {page}] Ошибка на {detail_url}: {e}", "red"), flush=True)
                continue
            time.sleep(delay)  # бережно к сайту
        if verbose:
            print(
                c(f"[PAGE {page}] ", "blue")
                + c("Готово. ", "green")
                + f"Всего накоплено: {len(all_items)}",
                flush=True,
            )
        # Промежуточная запись в файл после каждой страницы
        if output_file:
            with open(output_file, "w", encoding="utf-8") as f:
                json.dump(all_items, f, ensure_ascii=False, indent=2)
            if verbose:
                print(
                    c(f"[PAGE {page}] ", "blue")
                    + c(f"Промежуточно сохранено в {output_file}", "green"),
                    flush=True,
                )
    return all_items

if __name__ == "__main__":
    output_path = "poems.json"
    # start_page можно указать, чтобы продолжить с нужной страницы (например, 120)
    data = crawl(
        pages_to_fetch=494,
        start_page=96,
        delay=0.06,
        verbose=True,
        output_file=output_path,
    )  # поменяйте pages_to_fetch/start_page при необходимости
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"Сохранено в {output_path}. Всего записей: {len(data)}", flush=True)