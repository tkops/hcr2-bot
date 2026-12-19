---
name: sprueche
description: Sprüche des Tages und "Heute vor X Jahren"-Ereignisse für den Morgenpost im Teamchat sammeln - echte, belegte Zitate bekannter Personen und Filmfiguren sowie Chuck-Norris-Fakten (deutsch und international, vor allem lustig, für ein junges Publikum) nach data/quotes/, positive historische Ereignisse je Kalendertag nach data/history/, alles auf Deutsch und ohne Dubletten. Nutzen, wenn die Sammlung aufgefüllt werden soll, egal wie formuliert ("/sprueche", "neue Sprüche sammeln", "Spruch des Tages auffüllen", "die Sprüche gehen aus", "mehr lustige Zitate", "20 neue Sprüche Kategorie Motivation", "Ereignisse für Januar", "mehr Chuck-Norris-Witze", "heute vor x Jahren auffüllen", "es fehlen Ereignisse").
---

# Sprüche des Tages sammeln

Der Bot postet jeden Morgen um 07:00 einen Spruch in den Teamchat (`TEAMCHAT_CHANNEL_ID`,
derselbe Kanal wie das Match-Recap). Dieser Skill füllt die Sammlung auf.

Argument (optional): Anzahl und/oder Kategorie (`/sprueche 30`, `/sprueche humor 10`).
Ohne Angabe: **20 Stück**, verteilt auf die Kategorien, die am dünnsten sind.

## Die drei Regeln, über die nicht verhandelt wird

1. **Nichts ausdenken.** Jeder Spruch stammt wörtlich aus einer Quelle im Netz, und deren
   URL steht in `source`. Kein Umformulieren, kein Kürzen, das den Sinn ändert, kein
   „sinngemäß“. Wenn sich ein Spruch nicht auf einer Seite finden lässt, kommt er nicht rein
   — auch wenn er „bekannt“ ist.
2. **Nur belegte Zuschreibungen.** Ein großer Teil der Einstein-, Goethe-, Churchill-,
   Twain- und Buddha-Zitate im Netz ist falsch zugeschrieben. Deshalb ist die
   **Hauptquelle Wikiquote** (`de.wikiquote.org`, `en.wikiquote.org`), weil es dort getrennte
   Abschnitte für Belegtes und Zweifelhaftes gibt. Abschnitte wie **„Zugeschrieben“,
   „Fälschlich zugeschrieben“, „Unbelegt“, „Disputed“, „Misattributed“** und **„Zitate über
   …“ / „Quotes about …“** werden nicht verwendet. Zitatsammlungen ohne Belege (Spruchseiten,
   Pinterest, „Die 100 besten Zitate“) taugen höchstens als Ideengeber, nie als `source`.
3. **Keine Dubletten.** Das prüft `quote check`, auch für denselben Spruch in einer zweiten
   Übersetzung. Lies vor der Suche die vorhandenen Dateien, damit du nicht Zeit mit Sprüchen
   verbringst, die schon drin sind.

## Ablauf

### 1. Bestand ansehen

```bash
python3 hcr2.py quote check
```

Zeigt die Anzahl je Kategorie und die **nächste freie id**. Dazu die vorhandenen Texte
und Autoren in `data/quotes/*.json` lesen. Ein Autor darf öfter vorkommen, aber verteile:
nicht zehn neue Sprüche von derselben Person.

### 2. Suchen

Den **Rohtext** einer Wikiquote-Seite holen, nicht die per WebFetch zusammengefasste
Fassung: WebFetch lässt ein kleines Modell über die Seite gehen, und das glättet
Wortlaut und Schreibweise („daß“ → „dass“, ausgelassene Apostrophe). Genau so entsteht
ein Zitat, das es nicht gibt.

```bash
curl -s -A "hcr2-bot-quotes/1.0" "https://de.wikiquote.org/w/index.php?title=Karl_Valentin&action=raw"
```

Die Überschriften (`== Zitate mit Quellenangabe ==`, `== Fälschlich zugeschrieben ==`)
zeigen, welcher Abschnitt taugt. Wiki-Markup entfernen: `[[Ziel|Anzeige]]` → `Anzeige`,
`[[Wort]]` → `Wort`, `'''fett'''` → Text, `//` und `<br>` sind Zeilenumbrüche (im JSON
`\n`). Die alte Rechtschreibung des Originals bleibt („daß“, „giebt“). Eckige Klammern
mit Herausgeber-Einschüben (`[no hard work]`) gehören nicht zum Zitat. Mit WebSearch
findest du die passenden Personen und Seiten.

**Das Publikum ist jung.** Ziel ist: die Leute sollen informiert, aber vor allem belustigt
werden. Prüffrage für jeden Spruch: *Versteht eine 16-Jährige das ohne Erklärung und muss
schmunzeln?* Trockene Ironie, Bildungsbürger-Aphorismen und Bezüge auf Volkswirtschaft,
Philosophie oder Literaturbetrieb fallen durch — daran ist die erste Sammlung gescheitert
(Tucholsky, Lichtenberg und Ebner-Eschenbach mussten raus). Alte Rechtschreibung
(„daß“, „giebt“) ist ein Warnzeichen: meist ist dann auch der Witz zu alt.

Gute Fundgruben, ungefähr in dieser Reihenfolge:

- **Filme und Serien** (ausdrücklich erlaubt): die Filmseiten auf de.wikiquote tragen die
  deutsche Synchronfassung, z. B. `Die_Simpsons`, `Findet_Nemo`, `Ice_Age_–_Der_Film`,
  `Madagascar_(Film)`, `Zurück_in_die_Zukunft_(Film)`, `Der_Schuh_des_Manitu`,
  `Der_König_der_Löwen`, `Forrest_Gump`, die Star-Wars-Episoden. Übersichtsseiten wie
  `Shrek` oder `Ice_Age` listen nur die einzelnen Filme, dort weitersuchen.
  Eintrag: `lang: "de"` (die Synchronfassung ist der veröffentlichte Text), `author` = die
  Figur, `author_info` = `aus „<Filmtitel>“`. Dialoge nur, wenn eine Zeile allein trägt.
- **Fußball und Sport**: Lukas Podolski, Mehmet Scholl, Jürgen Klopp, Thomas Müller,
  Oliver Kahn, Muhammad Ali, Michael Jordan, Ayrton Senna — gern Sprüche, die selbst
  komisch sind, nicht nur Motivationsposter.
- **Comedians**: Hape Kerkeling, Otto Waalkes, Loriot, Heinz Erhardt, Karl Valentin
  (die Klassiker nur mit Sprüchen, die heute noch ohne Erklärung zünden).
- **international**: Douglas Adams, Terry Pratchett, Groucho Marx, Mark Twain (nur
  Belegtes, Twain ist ein Magnet für Falschzitate).

Die Kategorien steuern nur den Wochentag (Mo `motivation`, Mi `chucknorris`, Fr `humor`). Auch `weisheit`,
`motivation` und `teamgeist` dürfen lustig sein — „Tue es, oder tue es nicht. Es gibt
kein Versuchen.“ von Yoda ist besser als jeder Aphorismus.

Passt zum Team: kurz, morgentauglich, mit Augenzwinkern. **Nicht** aufnehmen: Politik,
Religion, Tod und Krankheit, Sex und Anzügliches, Alkohol und Drogen (Homers
„Auf den Alkohol …“ ist lustig, aber nicht als Gruß an ein junges Team), Spott über Gruppen, Sprüche über Frauen oder Männer (im
Team fahren beide), und keine Zitate von Personen, deren Name selbst ein Statement wäre
(Diktatoren, NS-Zeit, verurteilte Straftäter).

### 3. Auf Deutsch bringen

- **Deutsches Original** (`lang: "de"`): Text genau so übernehmen. Kein `original`, keine
  `translation`.
- **Fremdsprachiges Original**: der Originaltext gehört nach `original`, mit `lang`
  (`en`, `fr`, `la` …).
  - Steht auf der Quelle eine **veröffentlichte deutsche Übersetzung** (de.wikiquote nennt oft
    beides), dann diese nehmen: `translation: "published"`.
  - Sonst selbst übersetzen, `translation: "own"`. Treu übersetzen, kein „Verbessern“ der
    Pointe. Der Post zeigt das Original dann klein darunter, mit „eigene Übersetzung“.

### 4. Eintragen

Neue Einträge an die Datei der Kategorie anhängen (`data/quotes/<kategorie>.json`),
ids fortlaufend ab der nächsten freien. Ein Eintrag:

```json
{
  "id": 42,
  "text": "Ich kann allem widerstehen, nur der Versuchung nicht.",
  "original": "I can resist everything except temptation.",
  "lang": "en",
  "translation": "published",
  "author": "Oscar Wilde",
  "author_info": "irischer Schriftsteller",
  "source": "https://de.wikiquote.org/wiki/Oscar_Wilde",
  "category": "humor"
}
```

- `text` und `original` **ohne** umschließende Anführungszeichen, der Post setzt „…“ selbst.
- `author_info`: kurz und deutsch, damit das Team die Person einordnen kann
  („US-Schriftsteller“, „Formel-1-Weltmeister“, „deutscher Komiker“).
- `source`: die Seite, auf der der Spruch **steht**, nicht die Suchergebnisseite.
- Kategorien: `humor`, `motivation`, `weisheit`, `teamgeist`, `sport`. Montags bevorzugt der
  Bot `motivation`, freitags `humor`, an den anderen Tagen ist alles gleich.
- Eine bereits gepostete id wird **nie** neu vergeben oder für einen anderen Spruch benutzt:
  die DB hängt die Nutzung an die id. Einen Tippfehler korrigieren darfst du; ein Eintrag,
  der rausfliegt, wird gelöscht und in der DB deaktiviert.

### 5. Prüfen

```bash
python3 hcr2.py quote check
python3 -m unittest tests.test_quotes
```

`check` meldet fehlende Quellen, falsche Felder, doppelte ids, exakte Dubletten und
„looks like id N in other words“ (dieselbe Aussage anders formuliert). Eine Dublette wird
**nicht** umformuliert, bis sie durchgeht, sondern gestrichen.

### 6. Zeigen, nicht committen

Dem User die neuen Sprüche als Liste zeigen (Text, Autor, Kategorie, Quelle) und nennen,
welche du selbst übersetzt hast. In die DB kommen sie über `python3 hcr2.py quote sync`
(dev) bzw. über den Bot vor jedem Post. Nach prod kommen sie **nur über Git**, und
committet wird erst, wenn der User das sagt.

## Chuck-Norris-Fakten (Kategorie `chucknorris`)

Die Ausnahme von „echtes Zitat einer bekannten Person“: anonyme Internet-Witze **über**
Chuck Norris. Deshalb steht unter ihnen kein Autor — „— Chuck Norris“ wäre eine falsche
Zuschreibung —, der Post zeigt sie als `🥋 Chuck-Norris-Fakt: …`. Mittwochs bevorzugt.

- **Quelle:** `https://api.chucknorris.io` — jeder Witz hat dort einen festen Link, der in
  `source` steht. Suchen: `curl -s -A "hcr2-bot-quotes/1.0" "https://api.chucknorris.io/jokes/search?query=<wort>"`
  (ohne eigenen User-Agent antwortet die API Python mit 403).
- **Streng aussortieren** — die Datenbank ist ungefiltert, eine Stichprobe von sechs
  Witzen enthielt schon einen Vergewaltigungs- und einen Urin-Witz. Kategorien `explicit`,
  `political`, `religion` nie; dazu keine Gewalt gegen Menschen oder Tiere
  (Roundhouse-Kick gegen Naturgesetze ist ok), Tod, Sex, Körperausscheidungen, Alkohol,
  Nationalitäten, Frauen-/Männer-Witze, Witze auf Kosten anderer Promis, US-Kontext, nur
  englisch funktionierende Wortspiele, Varianten derselben Pointe.
- **Eintrag:** `"author": "Chuck-Norris-Fakt"`, `"author_info": "Internet-Witz"`,
  `"lang": "en"`, `"translation": "own"`, englischer Text exakt in `original`.

## Teil 2: „Heute vor X Jahren“

Unter dem Spruch steht, wenn es für den Kalendertag eins gibt, ein Ereignis:

```
📅 **Heute vor 138 Jahren** (1888): John Boyd Dunlop meldet den Luftreifen zum Patent an.
```

Das ist **keine Spruch-Kategorie**: ein Ereignis passt nur an einem Tag im Jahr. Es steht in
`data/history/<MM>.json` (eine Datei je Monat) und hat einen eigenen id-Raum.

`python3 hcr2.py quote stock` nennt die Tage der nächsten zwei Wochen ohne Ereignis;
`quote check` die nächste freie History-id. Montags erinnert der Bot im Admin-Channel, wenn
dort eine Lücke ist. Ziel: **zwei bis drei Ereignisse je Tag**, damit sich im Folgejahr nicht
dasselbe wiederholt (der Bot nimmt zuerst ein noch nie gepostetes).

### Nur Positives

Kein Krieg, auch kein Kriegsende oder Friedensschluss, keine Schlacht, kein Anschlag, kein
Unglück, keine Katastrophe, kein Todestag, keine Politik, keine Religion. Gut sind Erstflüge,
Entdeckungen, Erfindungen und Patente, Eröffnungen von Brücken, Bahnen und Museen,
Premieren von Filmen, Serien und Büchern, Weltrekorde, sportliche Titel, Nationalparks,
Welterbe. Fahrzeuge, Flug und Raumfahrt passen besonders zu einem Rennspiel-Team.
Auch hier gilt das junge Publikum: bevorzugt, was man kennt oder was zum Staunen bringt —
die erste Simpsons-Folge, das erste Kreuzworträtsel, ein Geschwindigkeitsrekord —
vor der Uraufführung einer Oper von 1787.

`quote check` lehnt Texte mit Wörtern wie „Krieg“, „Schlacht“, „stirbt“, „Explosion“,
„Militär“ ab. Das ist ein Netz und kein Filter, auf den man sich verlassen kann: ein
Ereignis, das im Kern traurig ist, gehört nicht hinein, auch wenn kein Reizwort darin steht.
Fällt eines durch die Prüfung, wird es **gestrichen**, nicht umformuliert, bis es durchgeht.

### Quelle

Die Tagesseiten der deutschen Wikipedia, Abschnitt `== Ereignisse ==`, darin nur die
Unterabschnitte **Wissenschaft und Technik, Kultur, Sport, Natur und Umwelt**, gelegentlich
Wirtschaft. **Nicht** „Politik und Weltgeschehen“, „Katastrophen“, „Religion“ oder
„Gesellschaft“. Rohtext wie bei Wikiquote:

```bash
curl -s -A "hcr2-bot-quotes/1.0" "https://de.wikipedia.org/w/index.php?title=7._Dezember&action=raw"
```

Ein Eintrag:

```json
{
  "id": 10,
  "day": "12-07",
  "year": 1888,
  "text": "John Boyd Dunlop meldet den Luftreifen zum Patent an.",
  "source": "https://de.wikipedia.org/wiki/7._Dezember"
}
```

- `text`: ein Satz, höchstens 280 Zeichen, im Präsens wie auf der Seite. Kürzen ist
  erlaubt, Fakten ändern nicht: Jahr, Ort, Namen und Zahlen wie in der Quelle.
- Steht dasselbe Ereignis auf zwei Tagesseiten unter verschiedenen Daten, weglassen.
- Das Jahr muss in der Vergangenheit liegen; v. Chr. als negative Zahl.
