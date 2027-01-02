import gzip
import json
import unittest

import server


class CatalogRegression(unittest.TestCase):
    def test_imdg_cards(self):
        data = json.loads(gzip.decompress(server.public_road_sea()))
        cards = data['imdg2025-card-data.json']
        provisions = data['imdg-special-provisions.json']['recordCodes']
        by_un = {}
        for j, ref in enumerate(cards['mapping']):
            if ref is None:
                continue
            card = cards['entries'][str(ref)]
            un = card['un']
            by_un.setdefault(un, []).append(card)
            for lang in ('Da', 'En'):
                for field in ('eqInner', 'eqOuter'):
                    self.assertNotRegex(card[field + lang], r'\bmg\b', un)
                if un == '1309' and card['packingGroup'] == 'II':
                    self.assertEqual(card['eqInner'+lang], '30 g')
                    self.assertEqual(card['eqOuter'+lang], '500 g')
                if un == '3560':
                    self.assertTrue(card['eqAllowed'])
                    self.assertEqual(card['labels'+lang], '6.1+8')
                    self.assertEqual(card['eqInner'+lang], '1 mL')
                    self.assertEqual(card['eqOuter'+lang], '300 mL')
                if un == '3554':
                    self.assertTrue(card['lqAllowed'])
                    self.assertEqual(card['lqInner'+lang], '5 kg')
            if un in ('3219', '3549'):
                self.assertIn('900' if un == '3219' else '975', provisions[str(j)])
        self.assertEqual(by_un['2028'][0]['packingGroup'], '–')
        for un, code in [('1005','T50'), ('3550','T6'), ('3109','T23'), ('3482','T13')]:
            self.assertEqual(by_un[un][0]['tankInstruction'], code)
        self.assertEqual(by_un['3550'][0]['tankSpecialProvisions'], 'TP33')
        self.assertEqual(by_un['1363'][0]['bulkContainer'], 'BK2')
        self.assertIn('BK1', by_un['3077'][0]['bulkContainer'])

    def test_missing_air_groups(self):
        for number, name in [('UN 1986','Alcohols'), ('UN 1988','Aldehydes')]:
            existing = dict(number=number, name=name+', flammable, toxic, n.o.s.',
                            id='original', hazard='3 (6.1)', group='III', options=[])
            catalog = server.complete_dgr68_groups(dict(entries=[existing], edition='68'))
            self.assertEqual(server.complete_dgr68_groups(catalog), catalog)
            self.assertEqual(catalog['entries'][0], existing)
            public = server.public_air_lookup(catalog, number)
            options = {r['group']: [o[:4] for o in r['options']] for r in public['records']}
            self.assertEqual(options['I'], [['cao','361',30,'L']])
            self.assertEqual(options['II'], [['lq','Y341',1,'L'], ['pax','352',1,'L'], ['cao','364',60,'L']])
            self.assertTrue(all(r['technicalRequired'] for r in catalog['entries'][1:]))

    def test_variant_review(self):
        base = dict(id='base', number='UN 9999', name='Test', group='II',
                    hazard='8', qualifier='low', options=[['pax','000',1,'L']])
        delta = dict(updates=[['UN 9999','Test','8','II','low',dict(qualifierDa='Lav')]],
                     variants=[dict(number='UN 9999', name='Test', group='II', hazard='8',
                                    qualifier='high', qualifierDa='Høj', allForbidden=True, options=[])])
        catalog = server.apply_dgr68_review(dict(entries=[base],edition='68'),delta)
        self.assertEqual(catalog,server.apply_dgr68_review(catalog,delta))
        results = server.public_air_lookup(catalog, 'UN 9999')['records']
        self.assertEqual([r['qualifierDa'] for r in results],['Lav','Høj'])
        self.assertEqual(results[1]['options'],[])
        self.assertTrue(results[1]['allForbidden'])
        self.assertEqual(catalog['entries'][0]['id'],'base')

    def test_shared_sea_packing(self):
        data = json.loads(gzip.decompress(server.public_road_sea()))
        cards = data['imdg2025-card-data.json']
        lookup = server.sea_lookup()
        self.assertEqual(len(lookup), 2938)
        self.assertEqual(lookup['2031-2']['ibcInstruction'], 'IBC02 (B15, B20)')
        for card in cards['entries'].values():
            if card.get('ibcInstruction'):
                for lang in ('Da', 'En'):
                    self.assertIn(card['ibcInstruction'], card['packing'+lang])

    def test_danish_imdg_properties(self):
        data = json.loads(gzip.decompress(server.public_road_sea()))
        cards = data['imdg2025-card-data.json']
        by_un = {}
        for card in cards['entries'].values():
            da, en = card['propertiesDa'], card['propertiesEn'].lower()
            by_un.setdefault(card['un'], []).append(da)
            if 'immiscible with water' in en:
                self.assertIn('ikke blandes med vand', da, card['un'])
                self.assertNotIn('Kan blandes med vand.', da, card['un'])
            if "slightly soluble" in en or "slightly miscible" in en:
                self.assertNotRegex(da.lower(), r"let (?:opløselig|blandbar)")
            self.assertNotRegex(da, r'Let antænde og|beroligende gasser|natriumnatrium|strejke hvor som helst')
        for un, phrase in [('0004', 'masseeksplosion'), ('1687', 'hydrogenazid'),
                           ('1786', 'mindst 25 vægt-% flussyre'), ('3119', 'Undtagelserne'),
                           ('3359', 'giftige eller kvælende')]:
            for text in by_un[un]:
                self.assertIn(phrase, text)
        self.assertNotIn('Picratol', by_un['0004'][0])
        self.assertIn('36 °C', ' '.join(by_un['1265']))
        self.assertIn('28 °C', ' '.join(by_un['1265']))
        self.assertIn('Kan blandes med vand.', by_un['1613'][0])
        self.assertIn('mindst 3 %', ' '.join(by_un['3065']))

    def test_column_17_matches_both_lists(self):
        data = json.loads(gzip.decompress(server.public_road_sea()))
        cards = data['imdg2025-card-data.json']
        for lang, source in [('En', 'adr2027-en.json'), ('Da', 'adr2027.json')]:
            for i, ref in enumerate(cards['mapping']):
                if ref is None:
                    continue
                card = cards['entries'][str(ref)]
                note = card['properties' + lang]
                self.assertEqual(data[source]['records'][i][30], note, card['un'])
                self.assertNotIn(note.strip(), ('Substance.', 'Stof.'))
                self.assertNotRegex(note, r'See entry above|to …|til \.\.\.')
                if card['un'] == '0004':
                    self.assertIn('1.1D', note)
                    self.assertIn('less than 10%' if lang == 'En' else 'mindre end 10 vægtprocent', note)
                    self.assertIn('mass explosion' if lang == 'En' else 'masseeksplosion', note)
                if card['un'] == '3389':
                    self.assertIn('corrosive' if lang == 'En' else 'ætsende', note)
                if card['un'] == '3232':
                    self.assertIn('Insoluble in water' if lang == 'En' else 'Uopløseligt i vand', note)
                if card['un'] == '1757':
                    self.assertNotRegex(note, 'strong acids|stærke syrer')

    def test_complete_adr_names_for_air_comparison(self):
        data = json.loads(gzip.decompress(server.public_road_sea()))
        english = data['adr2027-en.json']
        rows = server.catalog_rows()
        by_key = {row['id']: row for row in rows}
        for index, key in enumerate(server.public_list.read('list-extra')['variants']):
            record = english['records'][index]
            full = english['fullNames'].get(str(index), record[1])
            self.assertEqual(full, by_key[key]['en'], key)
            if record[0] == '0004':
                self.assertIn('less than 10', full)
                self.assertEqual(record[1], 'AMMONIUM PICRATE')
