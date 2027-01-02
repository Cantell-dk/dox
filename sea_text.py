"""IMDG 42-24, DGL 16b and 7.2.8. Generate both card and UI text from one vocabulary."""
GROUP_NAMES = [
    ('syrer','acids'), ('ammoniumforbindelser','ammonium compounds'),
    ('bromater','bromates'), ('chlorater','chlorates'), ('chloritter','chlorites'),
    ('cyanider','cyanides'), ('tungmetaller og deres salte, inkl. metalorganiske forbindelser','heavy metals and their salts, including organometallic compounds'),
    ('hypochloritter','hypochlorites'), ('bly og blyforbindelser','lead and its compounds'),
    ('flydende halogenerede kulbrinter','liquid halogenated hydrocarbons'),
    ('kviksølv og kviksølvforbindelser','mercury and its compounds'),
    ('nitritter og blandinger heraf','nitrites and their mixtures'), ('perchlorater','perchlorates'),
    ('permanganater','permanganates'), ('pulveriserede metaller','powdered metals'),
    ('peroxider','peroxides'), ('azider','azides'), ('alkalier','alkalis')]
GROUPS = {f'SGG{i}': pair for i,pair in enumerate(GROUP_NAMES,1)}
RULES = {
 1: ('Ved sekundær fareseddel for klasse 1 anvendes reglerne for 1.3, dog over for klasse 1 reglerne for den primære fare.',
     'Packages with a class 1 subsidiary label follow division 1.3 rules. Against class 1 goods use the primary hazard instead.'),
 26: ('Ekstra tværskibsafstand til klasse 2.1 og 3 på containerskibes dæk er mindst to containerpladser, på ro-ro-skibe 6 m.',
      'Additional transverse clearance from classes 2.1 and 3 is at least two container spaces on container ship decks and 6 m on ro-ro ships.'),
 34: ('Ved indhold af ammoniumforbindelser holdes godset adskilt fra chlorater (SGG4), perchlorater (SGG13) og eksplosivstoffer med chlorater eller perchlorater.',
      'If ammonium compounds are present, separate from chlorates (SGG4), perchlorates (SGG13) and explosives containing either.'),
 53: ('Må ikke stuves sammen med brændbart materiale i samme godstransportenhed.',
      'Do not stow combustible material in the same cargo transport unit.'),
 63: ('Adskilles fra klasse 1 i længderetningen med et helt mellemliggende rum eller lastrum.',
      'Separate longitudinally from class 1 with a complete compartment or hold in between.'),
 65: ('Adskilles fra klasse 1, undtagen 1.4, med et helt rum eller lastrum.',
      'Separate from class 1 except division 1.4 by a complete compartment or hold.'),
 67: ('Holdes adskilt fra 1.4. Adskilles fra 1.1, 1.2, 1.3, 1.5 og 1.6 i længderetningen med et helt mellemliggende rum eller lastrum. Undtagelsen gælder forenelighedsgruppe J.',
      'Separate from 1.4. For 1.1, 1.2, 1.3, 1.5 and 1.6 provide longitudinal separation with a complete intervening compartment or hold. Compatibility group J is excepted.'),
 68: ('Ved flammepunkt på højst 60 °C i lukket digel anvendes klasse 3, dog »væk fra« klasse 4.1.',
      'At flashpoints up to 60 °C (closed cup), apply class 3 rules but keep “away from” class 4.1.'),
 69: ('Aerosoler på højst 1 L følger klasse 9 og holdes adskilt fra klasse 1 undtagen 1.4. For større aerosoler og alle affaldsaerosoler anvendes den relevante underklasse i klasse 2.',
      'For aerosols up to 1 L apply class 9 rules and separate from class 1 except 1.4. For larger aerosols and all waste aerosols apply the relevant division of class 2.'),
 70: ('Arsensulfider holdes adskilt fra syrer (SGG1).','Separate arsenic sulphides from acids (SGG1).'),
 71: ('Inde i det komplette redningsudstyr er farligt gods, der indgår som en integreret del, undtaget fra adskillelsesreglerne i kapitel 7.2.',
      'Inside a complete life-saving appliance, chapter 7.2 segregation need not apply to dangerous goods integral to the appliance.'),
 72: ('Se tabellerne i 7.2.6.3.','Consult the tables in 7.2.6.3.'),
 77: ('Adskilles som klasse 8, dog uden krav om adskillelse fra klasse 7.',
      'Apply class 8 segregation, with no separation required from class 7.'),
 78: ('Adskilles fra 1.1, 1.2 og 1.5 i længderetningen med et helt mellemliggende rum eller lastrum.',
      'Separate longitudinally from 1.1, 1.2 and 1.5 with a complete compartment or hold in between.'),
}
for i, cls in {2:'1.2G',3:'1.3G',4:'2.1',5:'3',6:'5.1',74:'1.4G',76:'7'}.items():
    RULES[i] = (f'Adskilles som {cls}.',f'Apply segregation for {cls}.')
for i, refs in [(29,('7.3.4.2.2','7.7.3.7')),(50,('7.3.4.2.1','7.7.3.6'))]:
    RULES[i] = (f'Adskillelse fra fødevarer efter {refs[0]}, 7.6.3.1.2 eller {refs[1]}.',
                f'For separation from foodstuffs see {refs[0]}, 7.6.3.1.2 or {refs[1]}.')
TARGETS = {
 14: ('klasse 1 undtagen 1.4S','class 1 except 1.4S'),
 22: ('ammoniumsalte','ammonium salts'), 23: ('animalske eller vegetabilske olier','animal or vegetable oils'),
 25: ('klasse 2.1 og 3','classes 2.1 and 3'),
 27: ('eksplosivstoffer med chlorater eller perchlorater','explosives containing chlorates or perchlorates'),
 28: ('ammoniumforbindelser (SGG2) og eksplosivstoffer med ammoniumforbindelser eller -salte','ammonium compounds (SGG2) and explosives containing ammonium compounds or salts'),
 37: ('ammoniak','ammonia'), 39: ('ammoniumforbindelser (SGG2) undtagen ammoniumpersulfat (UN 1444)','ammonium compounds (SGG2) except ammonium persulphate (UN 1444)'),
 40: ('ammoniumforbindelser (SGG2) undtagen blandinger af ammonium-, kalium- og/eller natriumpersulfater','ammonium compounds (SGG2) except mixtures of ammonium, potassium and/or sodium persulphates'),
 43: ('brom','bromine'),44: ('carbontetrachlorid (UN 1846)','carbon tetrachloride (UN 1846)'),
 46: ('chlor','chlorine'),48: ('brændbart materiale, især væsker','combustible material, especially liquids'),
 52: ('jernoxid','iron oxide'),55: ('kviksølvsalte','mercury salts'),
 57: ('gods, der optager lugt','odour-absorbing cargo'),62: ('svovl','sulphur')}
TARGETS[41] = TARGETS[23]
for i, cls in enumerate(['3','4.1','4.3','5.1','6.2','7','8',None,'3','4.1','5.1','6.2','7'],7):
    if cls:
        TARGETS[i] = ('klasse '+cls,'class '+cls)
for i,g in {20:1,21:18,24:17,30:7,31:9,32:10,33:15,35:1,36:18,38:2,42:3,45:4,47:5,49:6,
            51:8,54:11,56:12,58:13,59:14,60:16,61:15}.items():
    TARGETS[i] = tuple(f'{name} (SGG{g})' for name in GROUPS[f'SGG{g}'])
AWAY = {*range(7,14),*range(20,25),*range(30,34)}
for i,(da,en) in TARGETS.items():
    if i in AWAY:
        RULES[i] = (f'Holdes »væk fra« {da}.', f'Keep “away from” {en}.')
    else:
        RULES[i] = (f'Holdes »adskilt fra« {da}.', f'Keep “separated from” {en}.')
TEXT = {k: ('Segregeringsgruppe for '+da+'.','Segregation group for '+en+'.') for k,(da,en) in GROUPS.items()}
TEXT.update({f'SG{i}': pair for i,pair in RULES.items()})


def explain(codes, assess, lang):
    lines = [('Se adskillelsestabellen i 7.2.4.', 'See the segregation table in 7.2.4.')[lang]]
    for code in codes:
        lines.append(code+' – '+TEXT[code][lang])
    if assess:
        lines.append(('Afsenderen vurderer relevante grupper ud fra de fysiske og kemiske egenskaber.',
                      'The consignor assesses applicable groups from the physical and chemical properties.')[lang])
    if any(code.startswith('SG') and not code.startswith('SGG') for code in codes):
        lines.append(('Ved krav om adskillelse i kapitel 7.2 må godset ikke være i samme godstransportenhed. Ved »væk fra« kan myndigheden godkende en løsning med tilsvarende sikkerhed (7.3.4.1).',
                      'Where chapter 7.2 requires segregation, use separate cargo transport units. For “away from”, the competent authority may approve equivalent safety in one unit (7.3.4.1).')[lang])
    return ' '.join(lines)

# Cantell card vocabulary, DGL 16a, 7.1.5 and 7.1.6.
TEXT.update({
    'H1': ('Holdes så tørt som det er praktisk muligt.', 'Keep as dry as reasonably practicable.'),
    'H2': ('Holdes så køligt som det er praktisk muligt.', 'Keep as cool as reasonably practicable.'),
    'H3': ('Under transport bør godset opbevares køligt og ventileret.', 'A cool, ventilated location is recommended during transport.'),
    'H4': ('Hvis der skal foretages rengøring af lastrum til søs, skal de fulgte sikkerhedsprocedurer og standardudstyr være mindst lige så effektive som det der anvendes i en havn. Indtil en sådan rengøring foretages, skal de lastrum, hvor asbest er transporteret, være lukkede, og adgang til disse rum er forbudt.', 'If cleaning of cargo spaces has to be carried out at sea, the safety procedures followed and standard of equipment used shall be at least as effective as those employed as industry best practice in a port. Until such cleaning is undertaken, the cargo spaces in which the asbestos has been carried shall be closed and access to those spaces shall be prohibited.'),
    'H5': ('Undgå såvidt muligt at håndtere emballagen/storeemballagen. Informer den relevante sundheds- eller veterinærmyndighed, såfremt personer eller dyr kan have været udsat for infektion.', 'English explanation is not present in the source spreadsheet.'),
    'SW1': ('Godset skal beskyttes mod varmekilder.', 'Must be protected from sources of heat.'),
    'SW10': ('Medmindre de transporteres i lukkede godstransportenheder, skal ballerne være tildækket korrekt med presenninger eller lignende. Lastrum skal være rene, tørre og fri for olie eller fedt. Ventilatorkapper, der fører ind i lastrummet, skal have gnistforebyggende skærme. Alle andre åbninger, indgange og luger, der fører til lastrummet, skal være lukket sikkert. Under midlertidig afbrydelse af lastning, når lugen forbliver afdækket, skal der holdes brandvagt. Under pålæsning eller afladning er rygning i nærheden forbudt, og brandslukningsudstyr skal være klar til øjeblikkelig drift.', 'Unless carried in closed cargo transport units, bales shall be properly covered by tarpaulins or the like. Cargo spaces shall be clean, dry and free from oil or grease. Ventilator cowls leading into the cargo space shall have sparking-preventing screens. All other openings, entrances and hatches leading to the cargo space shall be securely closed. During temporary interruption of loading, when the hatch remains uncovered, a fire-watch shall be kept. During loading or discharge, smoking in the vicinity shall be prohibited and fire-fighting appliances kept ready for immediate operation.'),
    'SW11': ('Lasttransportenheder skal være i skygge fra direkte sollys. Emballager i transportenheder skal opbevares således, at der er mulighed for tilstrækkelig luftcirkulation i hele lasten.', 'Cargo transport units shall be shaded from direct sunlight. Packages in cargo transport units shall be stowed so as to allow for adequate air circulation throughout the cargo.'),
    'SW12': ('Under hensyntagen til eventuelle supplerende krav angivet i transportdokumenterne.', 'Taking account of any supplementary requirements specified in the transport documents.'),
    'SW13': ('Under hensyntagen til eventuelle supplerende krav specificeret i den eller de kompetente myndigheds godkendelsesattester.', 'Taking account of any supplementary requirements specified in the competent authority approval certificate(s).'),
    'SW14': ('Kategori A gælder kun, hvis de særlige stuvningsbestemmelser i 7.4.1.4 og 7.6.2.8.4 i IMDG-koden overholdes.', 'Category A only if the special stowage provisions of 7.4.1.4 and 7.6.2.8.4 of the IMDG Code are complied with.'),
    'SW15': ('For metaltromler gælder stuvningskategori B.', 'For metal drums, stowage category B.'),
    'SW16': ('For enhedslaster i åbne godstransportenheder gælder kategori B.', 'For unit loads in open cargo transport units, stowage category B.'),
    'SW17': ('Kategori E gælder kun for lukket godstransportenhed og pallekasser. Ventilation kan være påkrævet. Det eventuelle behov for at åbne luger i tilfælde af brand for at give maksimal ventilation og at påføre vand i en nødsituation (og den deraf følgende risiko for skibets stabilitet ved oversvømmelse af lastrummet) skal overvejes inden lastning.', 'Category E, for closed cargo transport unit and pallet boxes only. Ventilation may be required. The possible need to open hatches in case of fire to provide maximum ventilation and to apply water in an emergency, and the consequent risk to the stability of the ship through flooding of the cargo space, shall be considered before loading.'),
    'SW18': ('Kategori A, når det transporteres i overensstemmelse med P650.', 'Category A, when transported in accordance with P650.'),
    'SW19': ('For batterier under SP 376 eller 377 gælder kategori C, undtagen på korte internationale rejser.', 'For batteries transported in accordance with special provisions 376 or 377, category C, unless transported on a short international voyage.'),
    'SW2': ('Emballager eller godstransportenheder skal opbevares mindst 3 m fra indkvartering, luftindtag, maskinrum og andre lukkede arbejdsområder.', 'Stay clear of living quarters.'),
    'SW20': ('Ved stuvning af uranylnitrathexahydratopløsning gælder kategori D.', 'For uranyl nitrate hexahydrate solution stowage, category D applies.'),
    'SW21': ('Ved stuvning af pyrofor uran- og thoriummetal gælder kategori D.', 'For uranium metal pyrophoric and thorium metal pyrophoric stowage, category D applies.'),
    'SW22': ('For aerosoler på højst 1 L gælder kategori A, for større aerosoler kategori B. For affaldsaerosoler og brugte gaspatroner som affald gælder kategori C og afstand til beboelsesrum.', 'Aerosols up to 1 L are category A, larger aerosols category B. Waste aerosols and waste gas cartridges are category C and must be kept clear of living quarters.'),
    'SW23': ('Ved transport i BK3 bulkcontainer, se 7.6.2.12 og 7.7.3.9.', 'When transported in BK3 bulk container, see 7.6.2.12 and 7.7.3.9 of the IMDG Code.'),
    'SW24': ('For særlige stuvningsbestemmelser, se 7.4.1.3 og 7.6.2.7.2 i IMDG-koden.', 'For special stowage provisions, see 7.4.1.3 and 7.6.2.7.2 of the IMDG Code.'),
    'SW25': ('For særlige stuvningsbestemmelser, se 7.6.2.7.3 i IMDG-koden.', 'For special stowage provisions, see 7.6.2.7.3 of the IMDG Code.'),
    'SW26': ('For særlige stuvningsbestemmelser, se 7.4.1.4 og 7.6.2.11.1.1 i IMDG-koden.', 'For special stowage provisions, see 7.4.1.4 and 7.6.2.11.1.1 of the IMDG Code.'),
    'SW27': ('For særlige stuvningsbestemmelser, se 7.6.2.7.2.1 i IMDG-koden.', 'For special stowage provisions, see 7.6.2.7.2.1 of the IMDG Code.'),
    'SW28': ('Som godkendt af den kompetente myndighed i oprindelseslandet.', 'As approved by the competent authority of the country of origin.'),
    'SW29': ('For motorer eller maskiner indeholdende brændstoffer med flammepunkt lig med eller større end 23 °C, er stuvningskategori A gældende.', 'For engines or machinery containing fuels with flashpoint equal or greater than 23°C, stowage Category A.'),
    'SW3': ('Skal transporteres under temperaturkontrol.', 'Shall be transported under temperature control.'),
    'SW30': ('For særlige stuvningsbestemmelser, se 7.1.4.4.5 i IMDG-koden.', 'For special stowage provisions, see 7.1.4.4.5 of the IMDG Code.'),
    'SW31': ('Stuves væk fra mulige antændelseskilder efter 7.4.2.3.2, 7.5.2.8 eller 7.6.2.2.2, alt efter hvad der gælder.', 'Keep clear of potential ignition sources under 7.4.2.3.2, 7.5.2.8 or 7.6.2.2.2, as applicable.'),
    'SW4': ('Overfladeventilation er nødvendig for at hjælpe med at fjerne eventuelle dampe.', 'Surface ventilation is required to assist in removing any residual solvent vapour.'),
    'SW5': ('Hvis lasten er under dæk, skal det stuves i et mekanisk ventileret rum.', 'If under deck, stow in a mechanically ventilated space.'),
    'SW6': ('Ved opbevaring under dæk skal mekanisk ventilation være i overensstemmelse med SOLAS-regel II-2/19 (II-2/54) for brandfarlige væsker med flammepunkt under 23 °C c.c.', 'When stowed under deck, mechanical ventilation shall be in accordance with SOLAS regulation II-2/19 (II-2/54) for flammable liquids with flashpoint below 23°C c.c.'),
    'SW7': ('Som godkendt af de kompetente myndigheder i de lande, der er involveret i forsendelsen.', 'As approved by the competent authorities of the countries involved in the shipment.'),
    'SW8': ('Ventilation kan være påkrævet. Det eventuelle behov for at åbne luger i tilfælde af brand for at give maksimal ventilation og at påføre vand i en nødsituation (og den deraf følgende risiko for skibets stabilitet ved oversvømmelse af lastrummet) skal overvejes inden lastning.', 'Ventilation may be required. The possible need to open hatches in case of fire to provide maximum ventilation and to apply water in an emergency, and the consequent risk to the stability of the ship through flooding of the cargo spaces, shall be considered before loading.'),
    'SW9': ('Sørg for en god gennemluftning til gods i sække. "Dobbelt strip" opbevaring anbefales - illustrationen i 7.6.2.7.2.3 viser, hvordan dette kan opnås. Under transporten skal der regelmæssigt foretages temperaturmålinger i varierende dybder i lastrummet, som skal registreres. Hvis lastens temperatur overstiger den omgivende temperatur og fortsætter med at stige, skal ventilationen lukkes.', 'Provide a good through ventilation for bagged cargo. Double strip stowage is recommended. The illustration in 7.6.2.7.2.3 shows how this can be achieved. During the voyage regular temperature readings shall be taken at varying depths in the hold and recorded. If the temperature of the cargo exceeds the ambient temperature and continues to increase, ventilation shall be closed down.'),
})

PROHIBITED = {'1512','2186','2455'}
PACKING = {
    '0514':'P135', '3553':'P200', '3554':'P003 (PP90)', '3555':'P303 (PP26)',
    '3556':'P912', '3557':'P912', '3558':'P912', '3559':'P902', '3560':'P001'
}
BATTERIES = {'3090','3091','3480','3481','3551','3552'}


def update_card(entry, record, lang, i):
    un = record[0]
    if un in PROHIBITED:
        entry['stowage'+lang] = entry['segregation'+lang]
    else:
        cat = record[25].split()
        lines = []
        if cat:
            category = cat[-1]
            if un == '1386':
                category = '(a) E / (b) A'
            lines.append(('Stuvningskategori ', 'Stowage category ')[i]+category+'.')
            if category in ('03','04','05'):
                lines.append(('På passagerskibe kun efter 7.1.4.4.6.', 'Passenger ships only under 7.1.4.4.6.')[i])
            if category == '05':
                lines.append(('På fragtskibe kun på dæk i lukket godstransportenhed.', 'Cargo ships require a closed cargo transport unit on deck.')[i])
            if category in ('D','E'):
                lines.append(('Se passagerbegrænsningen i 7.1.3.2.', 'Passenger limits apply under 7.1.3.2.')[i])
            if category in ('C','D'):
                lines.append(('Kun på dæk.', 'On deck only.')[i])
        for code in ' '.join(record[26:28]).split():
            lines.append(code+' – '+TEXT[code][i])
        entry['stowage'+lang] = ' '.join(lines) or '–'
    packing = 'packing'+lang
    if un in PACKING:
        entry[packing] = ('Se emballeringsforskrift ', 'See packing instruction ')[i]+PACKING[un]+'.'
    elif un == '2988':
        entry[packing] = entry[packing].replace('P410','P401')
    elif un == '3496':
        entry[packing] = ('Se SP 963. For IBC’er gælder IBC08.', 'See SP 963. For IBCs apply IBC08.')[i]
    elif un in BATTERIES:
        entry[packing] = ('Relevant forskrift afhænger af batteriets tilstand og forsendelsen. Se ',
                          'The applicable instruction depends on battery condition and consignment. See ')[i] + 'P903, P908, P909, P910, P911, LP903, LP904, LP905, LP906.'
    if un in ('1361','1362'):
        entry['special'+lang] = ('Se SP ', 'See SP ')[i]+('978' if un == '1361' else '979')+'.'


# IMDG 42-24, 2.1.1.4 and 2.1.2.2. Only for DGL column 17 "Substance."
# Retain the source marker on disk and expand it before projecting either language.
SUBSTANCE_CLASSIFICATION = {
    '1.1D': (
        'Det er et sekundært, detonerende eksplosivstof uden eget initieringsmiddel og uden drivladning. '
        'Der er fare for masseeksplosion, som kan berøre hele ladningen næsten øjeblikkeligt.',
        'It is a secondary detonating explosive without its own means of initiation or a propelling charge. '
        'There is a risk of a mass explosion affecting almost the entire load at once.'),
    '1.3C': (
        'Deflagrerende eksplosivstof. Ved brand er der mindre fare for trykbølger, udslyngning af sprængstykker eller begge dele. '
        'Der er ingen fare for masseeksplosion.',
        'Deflagrating explosive presenting a fire hazard with a minor risk of blast, projections or both. '
        'There is no mass explosion hazard.'),
    '1.4C': (
        'Deflagrerende eksplosivstof. Ved antændelse eller initiering under transport er faren begrænset, '
        'og virkningerne er i det væsentlige begrænset til kolliet.',
        'Deflagrating explosive presenting only a small hazard if ignited or initiated during transport. '
        'The effects are largely confined to the package.'),
}


def expand_substance_observation(entry):
    if entry['propertiesEn'].strip() != 'Substance.':
        return
    code = entry['class'].split('+')[0].strip()
    da, en = SUBSTANCE_CLASSIFICATION[code]
    if entry['un'] == '0004':
        da = ('UN 0004 omfatter tørt ammoniumpicrat og ammoniumpicrat fugtet med mindre end 10 vægtprocent vand. '
              'Klassifikationskoden er 1.1D. ' + da)
        en = ('UN 0004 covers dry ammonium picrate and ammonium picrate wetted with less than 10% water by mass. '
              'The classification code is 1.1D. ' + en)
    entry.update(propertiesDa=da, propertiesEn=en)
