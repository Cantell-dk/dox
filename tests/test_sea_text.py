import gzip
import json
import re
import unittest
import server


class SeaTextTest(unittest.TestCase):
    def test_shared_fields(self):
        data = json.loads(gzip.decompress(server.public_road_sea()))
        cards = data['imdg2025-card-data.json']
        rows = data['adr2027.json']['records']
        for j, (row, english, ref) in enumerate(zip(rows, data['adr2027-en.json']['records'],cards['mapping'],strict=True)):
            if ref is None:
                continue
            self.assertEqual(row[26:30],english[26:30])
            card = cards['entries'][str(ref)]
            for lang,i in [('Da',0),('En',1)]:
                for start,key in [(26,'stowage'),(28,'segregation')]:
                    text = card[key+lang]
                    expected = ' '.join(row[start:start+2]).split()
                    self.assertEqual(re.findall(r'\b((?:SGG?|SW|H)\d+) – ',text),expected, (j,row[0],text))
                    for code in expected:
                        self.assertIn(cards['segregationText'][code][i],text)
                self.assertNotIn('#N/A',str(card))
            if row[0]=='2988':
                self.assertIn('SG13', row[29].split())
                self.assertNotIn('SG33',row[29])
                self.assertIn('P401',card['packingEn'])
            if row[0]=='1512':
                self.assertEqual(row[28:30],['',''])
                self.assertIn('SP 900',card['segregationDa'])
            if row[0]=='3232':
                self.assertEqual(row[26], 'SW1 SW3')
        self.assertEqual(len({x[29] for x in rows if x[0]=='2031'}),2)

    def test_change_and_removal(self):
        for signature in ('3 SG35','3'):
            data = server.public_list.build(server.catalog_rows(),[],{signature:'1289'}, {})
            cards = data['imdg2025-card-data.json']
            j = next(i for i,row in enumerate(data['adr2027.json']['records']) if row[0]=='1289')
            card = cards['entries'][str(cards['mapping'][j])]
            for lang in ('Da','En'):
                self.assertEqual('SG35' in card['segregation'+lang], 'SG35' in signature)
                self.assertNotIn('SGG18',card['segregation'+lang])
