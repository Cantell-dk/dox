# Cantell Dox

En dansk portal til ADR-stofopslag og transportdokumenter med egne brugerkonti. Portalen bruger en Python-server med SQLite til lokal brug og PostgreSQL til cloudhosting. Ved lokal brug kræver den Python 3.11 eller nyere og en almindelig browser. JavaScript-biblioteker og billedfiler følger med pakken.

## Start på Windows

Åbn PowerShell i projektmappen. Opret den første administrator, og start derefter portalen.

```powershell
py -3 server.py --init-admin cantell@cantell.dk
py -3 server.py
```

Vælg en adgangskode, når programmet beder om den. Åbn [http://127.0.0.1:8000](http://127.0.0.1:8000), og log ind. På macOS og Linux bruges `python3` i stedet for `py -3`. Hvis du allerede har en installation, kan du fortsætte med dens database ved at angive dens datamappe i `CANTELL_DATA_DIR`. Tag backup, før du flytter databasen.

Administratoren kan oprette flere administratorer og almindelige brugere, ændre deres adgangskoder og aktivere eller deaktivere konti. Ved nulstilling eller deaktivering afsluttes den berørte brugers aktive sessioner.

## Start med Docker

```sh
docker compose build
docker compose run --rm dox --init-admin cantell@cantell.dk
docker compose up -d
```

Åbn [http://127.0.0.1:8000](http://127.0.0.1:8000). Docker gemmer SQLite-databasen i den navngivne volumen `dox-data` og gør som standard portalen tilgængelig på den lokale computer. Start administratoren på samme måde ved en ny volumen. Brug `docker compose stop` for at stoppe appen og beholde dataene.

Til drift med HTTPS kan `CANTELL_ORIGIN` sættes til portalens eksterne adresse, fx `https://dox.eksempel.dk`. Lad en HTTPS-proxy på værten videresende til `127.0.0.1:8000`. På en containerplatform bruges port 8000 og et vedvarende, privat drev til `/var/lib/cantell-dox`. Giv procesbruger 10001 skriverettighed til drevet. Kør én app-instans pr. SQLite-database.

## Azure Container Apps

Brug en dedikeret PostgreSQL-database og TLS med certifikat- og
værtsnavnekontrol (`sslmode=verify-full`). Med en brugertildelt administreret
Azure-identitet angives dens klient-id i `CANTELL_DATABASE_AZURE_CLIENT_ID`.
Angiv databaseværten, databasen og PostgreSQL-rollen i `CANTELL_DATABASE_URL`.
Appen henter selv et Microsoft Entra-token. Rollen skal have adgang til appens
database og skema. Ved adgangskodebaseret autentificering gemmes
forbindelsesstrengen som en Azure-hemmelighed.

Angiv portalens HTTPS-adresse med `--origin`, og brug port 8000. Portalen
opretter tabellerne ved opstart og gemmer konti, sessioner, kladder og adressebog
i databasen.

Når den nye database er tilsluttet, køres følgende i appens konsol for at
oprette den første administrator med en selvvalgt adgangskode:

```sh
python server.py --init-admin cantell@cantell.dk
```

En eksisterende SQLite-database flyttes ikke automatisk til PostgreSQL.
Behold den oprindelige database, hvis den indeholder konti eller kladder.

## GitHub

Opret et tomt, privat repository på GitHub, og kør følgende fra den udpakkede projektmappe. Erstat URL’en med din repository-adresse.

```sh
git init -b main
git add .
git commit -m "Initial Cantell Dox release"
git remote add origin https://github.com/EJER/cantell-dox.git
git push -u origin main
```

GitHub Actions kører tests ved push og pull requests. Kontrollér lokalt med `python -m unittest discover -s tests -v`. Databasen, brugerkonti og lokal konfiguration holdes uden for Git.

## Transportdokument og adressebog

Åbn **Transportdokument**, og skift mellem ADR, Multimodal og IATA øverst i editoren. Adresser og udsteder deles. ADR og Multimodal deler de samme godsoplysninger. IATA har egne felter pr. godslinje. Skiftet viser eller skjuler de ekstra felter til multimodal transport uden at fjerne deres værdier. En tidligere separat multimodal kladde kan indlæses fra editoren.

Når en PDF genereres, gemmes PDF-filen og transportdataene i kontoens historik på **Oversigt**. **Genåbn** åbner en redigerbar kopi af det genererede dokument uden at overskrive den aktuelle kladde.

**Importér JSON** kan åbne en vejtransportkladde eksporteret fra den oprindelige HTML. Poster med tvetydige eller ændrede godsbetegnelser skal vælges igen. Gamle kladder og adresser i den oprindelige browsers lokale lager overføres ikke automatisk. PDF'en indeholder de indtastede oplysninger og de valgte tabeldata. Forsendelsesspecifikke erklæringer og særbestemmelser angives i **Øvrige oplysninger**. Vælg kun frimængdeberegningen, når mængderne er angivet efter ADR 1.1.3.6.3. Formularen anvender faktor 50 for transportkategori 1 som standard i ADR 2027 og kan anvende overgangsbestemmelsen i 1.6.1.61, når den vælges.

Stofopslaget søger i ADR-listen, de supplerende IMDG-poster og det tilsluttede IATA-katalog. For de 28 ADR-poster uden valgbare godsbetegnelser viser stofvælgeren postens status. Søtransport bruger særskilte betegnelser, emballagegrupper og bestemmelser fra IMDG 42-24 i `imdg-supplement.json`. UN 2941 findes fortsat i IMDG 42-24. For UN 1327 viser Dox både betingelserne i IMDG SP 281 og 954 og luftreglerne efter A2 og A198 i 2026-opslaget. Det multimodale dokument henter EmS fra stofopslaget. Formularen markerer angivne marine pollutants og viser mulighederne for tank og bulk fra IMDG-kodens Dangerous Goods List ([MSC.556(108), ændring 42‑24](https://wwwcdn.imo.org/localresources/en/KnowledgeCentre/IndexofIMOResolutions/MSCResolutions/MSC.556%28108%29.pdf)). `imdg-defaults.json` grupperer ADR-posternes ID'er efter EmS-kode og oplysninger om marine pollutant (1), tank (2) og bulk (4). Oplysninger udelades, hvis matchende IMDG-poster er uenige. Blandinger og konkrete transportbetingelser kan kræve en særskilt vurdering.

Produktlisten deles af portalens brugerkonti. Hvert produkt knyttes til en post i ADR-stoflisten og kan få standardemballage, en miljøfaremarkering og standardvægte pr. kolli. For klasse 1 kan produktet have fast NEM pr. kolli eller en faktor, der ganges med godslinjens nettovægt. Fyrværkeriprodukter kan have en fast klassifikationsreference. Produktets standarder kopieres til godslinjen ved valg.

En administrator kan slå **Politi-profil** til ved oprettelse eller fra brugerens profil i Administration. Profilen giver adgang til de konfigurerede standardprodukter sammen med brugerens egne produkter. Sæt `CANTELL_POLICE_PRODUCTS` til en JSON-liste på serveren. Hver post har et `name`, et `classification`-ID fra stoflisten og et `packaging`-valg fra `packaging.json` eller en tom streng. De valgfri felter er `environmental`, `nameIndex`, `techDa`, `techEn`, `note` og `special376`. Brug en hemmelighed i Azure Container Apps til listen.

Frimængdeberegningen medtages automatisk, når transporten kan beregnes efter ADR 1.1.3.6 og holder sig inden for grænsen. Historikken gemmer PDF'en, når brugeren vælger **Download PDF**. Gentagne downloads fra samme transport erstatter PDF og oplysninger i den eksisterende post. Ryd kladden for at starte en ny transport.

## Datagrundlag

ADR 2025 er bygget fra dansk og engelsk tabel A i kapitel 3.2. ADR 2027 indeholder ændringerne fra UNECE-dokumenterne ECE/TRANS/WP.15/274, Corr.1, Add.1 og Add.1/Corr.1. Ændringerne til tabel A omfatter fire nye UN-numre, to nye varianter ved eksisterende UN-numre og sletning af UN 2941. ADR 2027-listen indeholder 2.944 tabelposter, hvor varianter tælles separat. De danske betegnelser og beskrivelser er afstemt mod tabel A i det danske udkast. De fem forskelle i ordlyd indlæses fra `catalog-da-draft.json`. Posternes ID’er og rækkefølgen af betegnelsesvalg bevares for gemte dokumenter.

- [Dansk ADR 2025 fra Færdselsstyrelsen og Beredskabsstyrelsen](https://www.brs.dk/da/nyheder-og-publikationer/publikationer2/alle-publikationer/2024/adr-konventionen---2025-udgaven/)
- [Engelsk ADR 2025, rettelsesblade og ændringer til ADR 2027 hos UNECE](https://unece.org/adr-2025-files)
- [WP.15-rapport 278, pkt. 38 og 41 om henholdsvis UN 3553 og transportkategorier](https://www.certifico.com/component/attachments/download/66894)
- [FN’s notifikation om ikrafttræden 1. januar 2027](https://treaties.un.org/doc/Publication/CN/2026/CN.395.2026-Frn.pdf)
- [Vektor Group, ADR 2027 Table A Synopsis, version 2026.09.1](https://vektorgroup.eu/adr-2027-changes), anvendt til krydstjek ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/))

Foto på login-siden af [Jeremi Joseph](https://unsplash.com/photos/a-semi-truck-driving-down-a-road-at-sunset-oILnSnA50-k), [Unsplash-licensen](https://unsplash.com/license). [Cantell-logo med Presto-branding](https://www.cantell.dk/image/catalog/images/logo/cantell_-_presto_logo_2_rgb.png) fra Cantells hjemmeside. Licenser for de medfølgende JavaScript-biblioteker ligger i `licenses`.


### IATA Shipper’s Declaration

Flyformularen bruger Section 4.2 til IATA-godsbetegnelser og pakkeinstruktioner, og PDF’en bruger Section 8’s kolonneformat. Dokumentet viser overpackens godslinjer samlet, efterfulgt af **Overpack Used**. Ved flere overpacks skal den enkelte overpack have sin egen mærkning. Den samlede mængde vises pr. UN- eller ID-nummer og enhed for hver overpack. Ved bruttomængder i kg G angives nettovægten separat til denne beregning.

Appen indeholder to demonstrationsposter for udgave 67. IATA-opslaget henter godsbetegnelse, klasse, emballagegruppe og pakkeinstruktioner fra den valgte DGR-udgave. Appen kan kun generere nye IATA-erklæringer for poster i det tilsluttede opslag for den valgte udgave. Katalogvalget kontrollerer angivet mængde og enhed pr. kolli mod den valgte instruktion. Feltet til teknisk betegnelse vises, når den engelske godsbetegnelse er stjernemarkeret, eller når posten har feltet `technicalRequired` sat. Klassificering, egnet emballage, forenelighed i overpacks, særlige bestemmelser samt landes og operatørers afvigelser kontrolleres af afsenderen.

Tilslut Cantells licenserede Section 4.2-data ved at montere en JSON-fil uden for Git og sætte `CANTELL_IATA_CATALOG` til filens sti. Importen forventer normaliserede data med en udgave og et stabilt, særskilt ID for hver variant. Brug kolonnerne G, I og K til henholdsvis `lq`, `pax` og `cao`. Tag kun valgbare instruktioner med. Forbudte poster kan have en tom `options`-liste. Navnet indeholder den præcise Proper Shipping Name, mens `qualifier` kan indeholde eventuelle særskilte kvalifikationer til visning i menuen. Tilføj eventuelt `"technicalRequired": true`, når en teknisk betegnelse er påkrævet. Det tredje og fjerde element i hver instruktion er henholdsvis mængdegrænsen og dens enhed. Angiv `null` og `""`, hvis der ikke er en numerisk grænse i tabellen.

```json
{
  "edition": "67",
  "entries": [
    {
      "id": "1088-acetal",
      "number": "UN 1088",
      "name": "Acetal",
      "hazard": "3",
      "group": "II",
      "options": [["lq", "Y341", 1, "L"], ["pax", "353", 5, "L"], ["cao", "364", 60, "L"]]
    }
  ]
}
```

Cantells arbejdsdatasæt `iata.json` (schema 1.0) kan også monteres via samme variabel. Udgaven
læses fra filens versionsfelt. Kun regulative hovedfelter indlæses. UPS-data bruges hverken til
pakkeinstruktioner eller mængdegrænser. Instruktioner med manglende eller ukendte mængdegrænser
kan ikke vælges. Feltet til teknisk betegnelse følger en eksplicit markering eller en stjerne
for den samme stofpost, herunder den tilsvarende historiske kilde i arbejdsdatasættet.
Arbejdsdatasættet og demonstrationsposterne vises med en markering om manglende verifikation.
For et kontrolleret, normaliseret katalog kan `verifiedAgainstDgr: true` angives pr. variant
eller for hele udgaven efter kontrol mod IATA DGR Section 4.2 og relevante addenda.

Antal kolli, emballage og emballagegruppe deles gennem den valgte stofvariant. IATA kan bruge
mængden pr. kolli fra ADR og Multimodal, når enhederne stemmer overens. En samlet mængde
omregnes ud fra antal kolli. Mængder med anden enhed, fx kg G, samt IATA-mængder fra ældre
kladder kan ligge separat. Tjek den viste mængde ved skift af pakkeinstruktion.

Kør regressionstests med `python -m unittest discover -s tests -v`. Med Playwright og Chromium
installeret tilføjer `CANTELL_BROWSER_TESTS=1` en browsertest, der skifter mellem alle tre
dokumenttyper og gennemser PDF'erne. Brug eventuelt `CANTELL_CHROMIUM_PATH` til en lokal Chromium.

### Selvbetjent brugeroprettelse

Standardbrugere oprettes på `/opret`. Del `/politi` med politiet og `/admin` med Cantells ansatte. De to indgange sender et engangslink til henholdsvis en adresse på præcis `politi.dk` eller `cantell.dk`. Modtageren vælger navn og adgangskode via linket inden for 30 minutter. På den almindelige indgang bekræftes adresser på de to arbejdsdomæner også, før standardkontoen oprettes. Eksisterende konti redigeres via Administration.

Konfigurér `RESEND_API_KEY` som en hemmelighed på Dox og `CANTELL_DOX_MAIL_FROM` som afsenderadresse på et domæne, der er verificeret hos Resend. Mailen bruger portalens konfigurerede offentlige origin til bekræftelseslinket.

### Sammenlæsning

Editoren vurderer hvert par af valgte godslinjer. ADR-kontrollen bruger faresedler,
klassifikationskode og LQ efter 7.5.2. IATA-kontrollen bruger den valgte
DGR 67-post og overpack. Andre udgaver og tvetydige tilfælde henvises til
manuel vurdering. En stuvningsadvarsel blokerer ikke i sig selv et dokument.

IMDG-klassereglerne er baseret på ændring 42-24, 7.2.4. Filen
`imdg-segregation.json` grupperer UN-numre med ens udtrukket klasse,
sekundærfarer og SG-/SGG-koder fra IMO-resolution MSC.556(108), kapitel 3.2,
kolonne 3, 4 og 16b. Koderne er et supplement til den konkrete tabelpost.
Varianter uden entydig dækning samt klasse 1 kræver særskilt vurdering.

For N.O.S.-stoffer, der ikke allerede er omfattet af en segregationsgruppe i
IMDG 42-24, skal afsenderen i det multimodale dokument vælge en eller flere
SGG-koder (eller bekræfte, at ingen gruppe er relevant). Dox angiver den valgte
gruppe efter godsbeskrivelsen som “IMDG Code segregation group SGG…” jf.
3.1.4.2, 5.4.1.5.11.1 og 7.2.5.2. Vurderingen foretages af afsenderen; den
udledes ikke af UN-nummeret. Valget gemmes pr. godslinje, bruges i de
eksisterende stuvningsadvarsler og nulstilles ved ændring af stofpost,
produkt eller teknisk betegnelse. De 3.1.4.4-medlemskaber, der mangler i det
entydige DGL-indeks, er suppleret i `public/segregation.js`; øvrige SG-koder
for disse poster skal fortsat kontrolleres manuelt.

### Væsker i dokumenteditoren

Dox bruger ADR 2027, 1.1.3.6.3, til at beregne frimængden for væsker i liter. En godslinjes densitet gælder for alle dens emballagelinjer. Ved indtastning i kg divideres nettomassen med densiteten i kg/L. Ved skift fra L til kg ganges med densiteten. Uden densitet kan man stadig dokumentere kg, men en berørt godslinje udelukker en samlet pointangivelse. Ved skift af enhed uden omregningsgrundlag skal mængden indtastes igen. Bekræft væskestatus med ”Godset er flydende” ved tvetydige poster.

`liquids.json` er en lokal opslagstabel. Nøglen består af postens id i ADR 2027 og godsbetegnelsens nulbaserede indeks, fx `1090-1:0`. Editor og test kontrollerer også den engelske betegnelse. Ved nye udgaver skal hver variant matches på ny mod UN-nummer, godsbetegnelse og emballagegruppe.

- `kgL` er referencedensiteten i kg/L for det rene stof ved 20 °C. Kilde [Burdick & Jackson, Density, Louisiana State University](https://macro.lsu.edu/howto/solvents/Density%20.htm). Kontrollér temperatur, koncentration og densitet mod produktdata. Der er ingen temperaturkorrektion. Ved tvivl anvendes det faktiske volumen.
- `cc` er flammepunktet i °C i lukket kop fra Cantells IMDG-dataark 42-24, feltet propertiesEn i imdg2025-card-data.json. Ved intervaller foreslås den laveste værdi og `max` viser den øverste. `below` bevarer en streng øvre grænse med tegnet <. Der udledes ingen lukket-kop-værdi af åben kop, emballagegruppe eller sammensætningsafhængige værdier. Kontrollér tabellen ved overgang til en ny IMDG-udgave.
- Manuelle værdier har forrang og følger kladden. Affald og varer fra produktlisten får ingen automatisk referenceværdi. Ved skift af stof, variant, affaldsstatus eller produkt nulstilles de tidligere værdier. Kontrollér referenceværdierne mod sikkerhedsdatabladets punkt 9.


### DGR 67 → 68 (arbejdsdata)
Behold den normale 67-fil via `CANTELL_IATA_CATALOG`. Montér den separate, normaliserede
Cantell 68-arbejdsfil uden for Git og angiv stien i `CANTELL_IATA_CATALOG_68`.
Opslag vælger den tilsluttede udgave efter kalenderåret i Europe/Copenhagen.
Kun gældende udgave vises i editoren, uden udgavevalg. Gemte PDF-filer ændres ikke. Ved åbning af en gammel kladde opdateres udgaven og tidligere pakkeinstruktioner og godkendelser nulstilles.
Hvis 68-filen ikke er tilsluttet, anvendes den faktiske tidligere udgave med tydelig
udgaveangivelse (ingen ommærkning). Arbejdsdata mærkes tydeligt og er ikke en officiel
IATA-tabel eller et bevis for kontrol mod DGR 68. Kontroller forsendelser mod DGR,
herunder pakkeregler, særlige bestemmelser, Q, segregation og operator-/statsvariationer.
Bevar kildetilskrivning i den separate katalogfils metadata. Test både 67 og 68 uden
at skifte produktionsvolumen eller udrulle et utestet katalog.
