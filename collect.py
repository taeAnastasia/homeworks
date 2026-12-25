"""Повторный сбор из ЭБИД. Запускать отдельно от анализа."""
import json
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

ROOT = 'https://docs.historyrussia.org'
START = ROOT + '/ru/nodes/317052-dokumenty'
NOTES = ROOT + '/ru/nodes/316879'


def download(url, filename):
    path = Path('cache') / filename
    if path.exists():
        return path.read_text(encoding='utf-8')

    for pause in [0.8, 3, 10]:
        time.sleep(pause)
        try:
            response = requests.get(url, timeout=45)
            response.raise_for_status()
            text = response.content.decode('utf-8-sig')
            if filename.endswith('.json'):
                if not json.loads(text).get('text', '').strip('\ufeff \n'):
                    raise ValueError('Пустой текст скана')
            elif 'nodes-grid' not in text and 'initDocview(' not in text:
                raise ValueError('Не найдены каталог или просмотрщик')
            path.write_text(text, encoding='utf-8')
            return text
        except (requests.RequestException, ValueError) as error:
            print(url, error)
    raise RuntimeError('Не удалось получить страницу. Повторите запуск позже. ' + url)


def parse_list(html):
    soup = BeautifulSoup(html, 'html.parser')
    rows = []
    for item in soup.select('.nodes-grid li[data-id]'):
        link = item.select_one('.name a')
        rows.append(
            {
                'id': int(item['data-id']),
                'title': link.get_text(' ', strip=True),
                'url': urljoin(ROOT, link['href']),
            }
        )
    if not rows:
        raise ValueError('Не найдены записи каталога')
    link = soup.select_one('a[rel="next"]')
    next_url = None
    if link:
        next_url = urljoin(ROOT, link['href'])
    return rows, next_url


def viewer(html):
    settings = html.split('initDocview(', 1)[1].lstrip()
    return json.JSONDecoder().raw_decode(settings)[0]


def get_card(card_id):
    url = ROOT + '/ru/nodes/' + str(card_id)
    return download(url, f'card_{card_id}.html')


def parse_card(html):
    soup = BeautifulSoup(html, 'html.parser')
    fields = {}
    for row in soup.select('tr'):
        cells = row.select('td')
        if len(cells) == 2:
            name = cells[0].get_text(strip=True)
            values = []
            for link in cells[1].select('a'):
                values.append(link.get_text(' ', strip=True))
            fields[name] = ' | '.join(values)

    pages = []
    for page in viewer(html)['pages']:
        pages.append(page['id'])
    return {
        'kind': fields.get('Виды документов', ''),
        'author': fields.get('Автор документа', ''),
        'archive': fields.get('Шифр', ''),
        'pages': pages,
    }


def get_scan(page_id):
    url = ROOT + '/ru/pages/' + str(page_id) + '/read'
    result = download(url, f'scan_{page_id}.json')
    return json.loads(result)


def collect():
    # Храним удачные ответы, чтобы после обрыва запрашивать только недостающие.
    Path('cache').mkdir(exist_ok=True)
    index, records = [], []
    url = START
    while url:
        if url in index:
            raise ValueError('Повтор страницы каталога')
        index.append(url)
        html = download(url, f'catalog_{len(index)}.html')
        rows, url = parse_list(html)
        records.extend(rows)
        print('Карточек в каталоге', len(records))

    if len({row['id'] for row in records}) != len(records):
        raise ValueError('В каталоге дублируются идентификаторы')

    outgoing = {}
    for row in records:
        row.update(parse_card(get_card(row['id'])))
        if row['kind'] == 'Письмо':
            for page_id in row['pages']:
                key = str(page_id)
                if key not in outgoing:
                    outgoing[key] = get_scan(page_id)['text']

    book = viewer(download(NOTES, 'book.html'))
    notes = {}
    for number in range(17, 683):
        page_id = book['pages'][number - 1]['id']
        text = get_scan(page_id)['text'].lstrip('\ufeff')
        notes[str(number)] = {
            'url': f'{ROOT}/ru/pages/{page_id}/read',
            'text': ' '.join(text.split())
        }
        if len(notes) % 50 == 0:
            print('Страниц примечаний', len(notes))

    return {'index': index, 'cards': records, 'outgoing': outgoing, 'notes': notes}


if __name__ == '__main__':
    result = collect()
    # Отдельное имя сохраняет версию, на которой основаны выводы.
    Path('data').mkdir(exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    table = str.maketrans('\u0451\u0401\u2014\u2013', 'еЕ--')
    Path('data/source_new.json').write_text(text.translate(table), encoding='utf-8')
    print('Готово. Результат в data/source_new.json')
