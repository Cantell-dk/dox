"""Public ADR/IMDG projection. Only catalogue fields and public card content."""
import sea_text
import gzip
import hashlib
import json
from pathlib import Path

COLUMNS = '3b 4 5 6 7a 7b 8 9a 9b 10 11 12 13 14 15 16 17 18 19 20'.split()


def read(name):
    with gzip.open(Path(__file__).with_name(name+'.json.gz'), 'rt', encoding='utf8') as f:
        return json.load(f)


def localized(row, meta, lang):
    c = row['c']
    more = meta[lang]
    name = row[lang]
    # The English page uses abbreviated shipping names. Invalidate an old
    # abbreviation immediately when its underlying Dox name changes.
    if 'short' in more and hashlib.sha256(name.encode()).hexdigest()[:16] == more['short'][0]:
        name = more['short'][1]
    result = [row['un'], name, row['cl']] + [c.get(key, '') for key in COLUMNS] + [''] * 8
    for i in (3, 5, 20):
        pair = more.get(str(i))
        if pair and result[i] == pair[0]:
            result[i] = pair[1]
    for i in (4, 12, 23, 25, 26, 27, 30):
        result[i] = result[i] or more.get(str(i), '')
    if result[17]:
        category, sep, tunnel = result[17].rpartition(' (')
        if not sep:
            raise ValueError('Invalid transport category '+row['id'])
        if lang == 'en':
            category = category.replace('Se SP', 'See SP')
        result[17] = '\n'.join(filter(None, (category, more.get('threshold'), '('+tunnel)))
    return result


def build(rows, defaults, groups, supplements):
    extra, cards = read('list-extra'), read('sea-cards')
    for card in cards['entries'].values():
        sea_text.expand_substance_observation(card)
    variants = extra['variants']
    index = {r['id']: r for r in rows}
    if len(index) != len(rows) or index.keys() != variants.keys():
        raise ValueError('Reconcile ADR IDs with IMDG card mappings')
    sea = {i: (ems, flags) for ems, flags, ids in defaults for i in ids.split()}
    sg = {u: signature.split() for signature, numbers in groups.items() for u in numbers.split()}
    output = {lang: dict(extra[lang], records=[]) for lang in ('da', 'en')}
    # Keep abbreviated list and shipping names intact. The detail view can
    # compare an air qualifier with the complete description of this exact row.
    output['en']['fullNames'] = {}
    # Preserve the order of the public supplement, including change markers,
    # split IMDG entries and provision indices, independent of ADR input order.
    cards['segregationText'] = sea_text.TEXT
    card_codes = {}
    seen = {}
    for j, (key, meta) in enumerate(variants.items()):
        row = index[key]
        un = row['un']
        if (key.split('-')[0], meta['class'], meta['group']) != (un, row['cl'], row['c'].get('4','')):
            raise ValueError('ADR variant changed '+key)
        ref = cards['mapping'][j]
        entry = cards['notListed'][str(j)] if ref is None else cards['entries'][str(ref)]
        if entry['un'] != un:
            raise ValueError('Incorrect IMDG variant '+key)
        ems, flags = sea.get(key, ('', 0))
        ems = supplements.get(un, {}).get('ems') or ems or meta.get('ems', '')
        if ref is not None and key in sea:
            marine = bool(flags & 1)
            if seen.setdefault(ref, marine) != marine:
                raise ValueError('Split IMDG marine marking '+key)
            if marine:
                entry.update(marinePollutantDa='Ja', marinePollutantEn='Yes')
            elif entry['marinePollutantEn'] == 'Yes':
                entry.update(marinePollutantDa='Måske', marinePollutantEn='Maybe')
        for lang, payload in output.items():
            record = localized(row, meta, lang)
            if lang == 'en' and record[1] != row['en']:
                payload['fullNames'][str(j)] = row['en']
            if ref is not None:
                record[24] = ems
                # IMDG DGL column 17 is shared by the table and the PDF in both languages.
                record[30] = entry['propertiesDa' if lang == 'da' else 'propertiesEn']
                # MSC.556(108) DGL column 16a
                if un == '0513':
                    record[25] = ('Kategori ' if lang == 'da' else 'Category ') + '01'
                if un == '1056':
                    record[26] = ''
                if un == '3232':
                    record[26] = 'SW1 SW3'
                for pos, prefix in ((28, 'SGG'), (29, 'SG')):
                    codes = [x for x in sg.get(un, []) if x.startswith(prefix) and x[len(prefix):].isdigit()]
                    # A present signature is complete, including intentionally empty columns.
                    record[pos] = ' '.join(codes) if un in sg else meta.get(prefix, '')
            payload['records'].append(record)
        if ref is None:
            continue
        codes = tuple(' '.join(record[28:30]).split())
        if ref in card_codes:
            if card_codes[ref] != codes:
                raise ValueError('Conflicting segregation variants '+key)
            continue
        card_codes[ref] = codes
        assess = 'Bemærk' in entry['segregationDa']
        for i, lang in enumerate(('Da','En')):
            if un in sea_text.PROHIBITED:
                entry['segregation'+lang] = ('Transport er forbudt (SP 900).','Transport is prohibited (SP 900).')[i]
            else:
                entry['segregation'+lang] = sea_text.explain(codes, assess, i)
            sea_text.update_card(entry, record, lang, i)
            if entry.get('alternate'+lang):
                entry['special'+lang] += ' ' + entry['alternate'+lang]
            if entry.get('packingCodes'):
                entry['packing'+lang] += ' ' + entry['packingCodes'] + '.'
            if entry.get('ibcInstruction') and entry['ibcInstruction'] not in entry['packing'+lang]:
                entry['packing'+lang] += ' ' + entry['ibcInstruction'] + '.'
    return {'adr2027.json':output['da'], 'adr2027-en.json':output['en'],
            'imdg2025-card-data.json':cards, 'imdg-special-provisions.json':read('sea-provisions')}


def spreadsheet(records):
    from io import BytesIO
    from xml.sax.saxutils import escape
    from zipfile import ZipFile, ZIP_DEFLATED
    out = BytesIO()
    rows = []
    for i, record in enumerate(records, 3):
        cells = ''.join(f'<c r="{chr(65+j)}{i}" s="2" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
                        for j, value in enumerate(record[:23]))
        rows.append(f'<row r="{i}" ht="54" customHeight="1">{cells}</row>')
    with ZipFile(Path(__file__).with_name('list-layout.xlsx')) as template, ZipFile(out, 'w', ZIP_DEFLATED) as result:
        for name in template.namelist():
            part = template.read(name)
            if name == 'xl/worksheets/sheet1.xml':
                part = part.replace(b'<!--records-->', ''.join(rows).encode())
            result.writestr(name, part)
    return out.getvalue()
