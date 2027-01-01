---
name: match-video
description: Ergebnisse eines Team-Matches aus dem Standings-Video auslesen - beim Endstand als matchscore in die DB, beim Zwischenstand (Uhr läuft noch) als Bericht ohne Schreiben; danach das Siegerpodest-Bild samt Tabellenstand und Matchpunkten, den Recap-Text und den Battle-Stand nach Discord posten. Immer nutzen, wenn zu einem Match Ergebnisse eingetragen, ausgewertet oder importiert werden sollen und kein Excel-Sheet genannt ist - egal wie es formuliert ist ("/match-video 801", "Video auswerten", "Ergebnisse aus dem Video", "schreib die Daten für Match 801 in die DB", "trag Match 801 ein", "Match 801 auswerten", "neues Video ist hochgeladen", "Zwischenstand", "wer ist noch nicht gefahren", "wer kann sich noch steigern") - und ebenso, wenn nur gepostet werden soll ("Podest posten", "Siegerpodest", "Recap", "schreib was in den Teamchat", "Ergebnis ins Team posten", "Battle-Stand posten").
---

# Match-Video auswerten

Liest den Stand eines Team-Matches aus dem Video und schreibt Score und Points
direkt nach `matchscore` — ohne Excel-Umweg.

Argument: die Match-ID.

**dev oder prod?** Ohne Zusatz im Auftrag ist **dev** gemeint. `HCR2`, `POST` und `READ` unten
sind Kürzel, keine Kommandos: was sie in dev und prod heißen und wie Dateien nach prod
kommen (`hcr2-prod put`, dann `@name`), steht in `CLAUDE.md` unter „dev oder prod:
`hcr2-prod`". Ausgeschriebene `python3 hcr2.py video …`-Befehle laufen immer lokal.

**Zuerst entscheiden, welcher der beiden Modi gilt** — das steht im Videokopf, nicht im
Auftrag: läuft dort noch ein Countdown (`16 h 07 m`), ist es ein **Zwischenstand** →
[Modus Zwischenstand](#modus-zwischenstand-die-uhr-läuft-noch), Schritte 1–5 gelten
gleich, Schritt 6 und 7 sind andere. Kein Countdown = Endstand = der Ablauf unten.
Im Zweifel nachfragen: eine Zwischenlesung als Endergebnis zu schreiben, macht aus
„noch nicht gefahren" ein „unentschuldigt gefehlt".

- **Fehlt sie**, `HCR2 match list` zeigen und nachfragen. Nicht raten — das
  Video landet sonst auf dem falschen Match.
- **Gibt es das Match noch nicht** (`❌ No match found.`), nicht selbst anlegen: melden
  und `HCR2 match add ...` vorschlagen. Gegnername und Event stehen im
  Videokopf. **Nach dem Datum nicht fragen** — ohne `--start` leitet `match add` es selbst
  ab (letztes Match des Monats + 2 Tage, sonst Monatserster), und das ist das richtige.
- Ist im Verzeichnis eine `results.json` von einem früheren Durchgang, wird sie bei
  Schritt 6 überschrieben — vorher kurz erwähnen, falls sie fremde Zahlen enthält.

## Ablauf

### 1. Frames erzeugen

```bash
python3 hcr2.py video frames --match <id> [--season <n>]
```

`--season` ist nötig, wenn das Match nur in prod steht und die dev-DB es nicht kennt; die
Saison zeigt `HCR2 match show --id <id>`.

Das lädt das Video aus `Power-Ladys-Scores/Team-Event/S<season>/` (dort liegen auch die
Match-Sheets) nach `tmp/video/<id>/` und schneidet es mit 1 fps in Frames.

- **⚠️ zum Dateinamen ernst nehmen.** Heißt die Datei nicht `<id>.mp4`, hat der Befehl
  nur geraten. Vor dem Weitermachen mit `python3 hcr2.py video list --match <id>`
  prüfen und ggf. `--file <name>` setzen.
- **❌ ffmpeg not found** → `pip3 install --user imageio-ffmpeg` (bringt ein statisches
  ffmpeg mit, kein root nötig). Ohne ffmpeg geht dieser Weg nicht.

### 2. Kader laden

```bash
HCR2 video roster --match <id>
```

Gibt ID, Name und Alias aller aktiven PLTE-Spielerinnen aus. Das ist die
Zuordnungstabelle für Schritt 3.

### 3. Frames lesen

Frames der Reihe nach mit dem Read-Tool ansehen (`tmp/video/<id>/frames/frame_*.jpg`),
mehrere pro Durchgang.

**Aufbau einer Zeile**, von links nach rechts:

```
Points | Platz | Flagge + Spielername | Pokal-Icon | Score
```

- **Points** = kleine Zahl ganz links (Turnierpunkte, z. B. 262)
- **Score** = große Zahl ganz rechts (Fahrpunkte, z. B. 43 635)
- **Zeilenfarbe ist maßgeblich, nicht die Flagge**: gelb = Power-Ladys, blau = Gegner.
  Unsere Leute haben Flaggen aus aller Welt, im Gegnerteam sind ebenfalls deutsche dabei.
- Im **Kopfbereich** stehen die beiden Teamsummen und **beide Teamnamen**: links
  Power-Ladys, rechts der Gegner. Summen als `score_ladys` / `score_opponent` notieren,
  den Gegnernamen als `opponent` — genau so, wie er im Video steht.
- Nur unsere Spielerinnen werden erfasst, Gegner nicht.

**Platznummern lückenlos protokollieren**, Platz 1 bis Ende. Fehlt ein Bereich, gezielt
nachschneiden statt raten:

```bash
python3 hcr2.py video frames --match <id> --start 00:00:42 --duration 6 --fps 3
```

Sind die letzten Frames identisch, ist das Listenende erreicht.

**Zu klein zum Lesen?** Ranglistenbereich zuschneiden und in voller Auflösung ziehen
(`--width 0` überspringt das Skalieren):

```bash
python3 hcr2.py video frames --match <id> --crop 1400:1600:1200:400 --width 0
```

### 4. Namen zuordnen — der fehleranfälligste Teil

Die Namen im Video weichen regelmäßig von der DB ab:

- **Umbenennungen sind normal.** Über Kontext zuordnen (Flagge, gelbe Zeile, plausibler
  Platz), nicht über exakte Textgleichheit.
- **Spieler-ID 50 („-7-")** benennt sich besonders oft um. Konstante: immer eine 7 im
  Namen, meist am Ende (z. B. „PAX - 7"). Diese Zuordnung ist verlässlich.
- **Sonderzeichen** sind in der DB durch Standardzeichen ersetzt, weil sie auf einer
  deutschen Tastatur eingebbar sein müssen. `@` bleibt, alles Exotischere ist
  transliteriert: £ → L/J, π → n, Ł → L, Ĺ → L. Ein Videoname „£@π" ist also der
  DB-Eintrag „J@n". Solche Namen im Vollauflösungs-Crop lesen, nicht im skalierten Frame.
- **Ähnliche Namen im selben Kader** (z. B. „J@n" ID 675 und „PL|J@n" ID 486) getrennt
  zuordnen und beide Treffer explizit prüfen.

Unsichere Zuordnungen in `note` festhalten — sie erscheinen in der Vorschautabelle.

**Gelbe Zeile, die zu niemandem im Kader passt:** erst Umbenennung ausschließen, dann in
den Kanälen aus [Schritt 5a](#5a-unklarheiten-über-einzelne-spieler-die-drei-kanäle)
nachsehen. Ist es ein Neuzugang, wird er angelegt — zusammen mit der Bestätigung aus
Schritt 7, nicht vorher.

**Neu angelegt wird, wer in der Rangliste des Match-Videos steht** — auch mit Score „--":
eingeloggt und nicht gefahren ist eine Teilnahme und bekommt die übliche Zeile
(`score` 0, `points` 0, `checkin` 1). **Nicht** angelegt wird, wer zwar im Team ist, aber
noch gar nicht mitfahren konnte (Beitritt nach Matchstart) und deshalb nicht in der
Rangliste steht. Ein Beitritts-Screenshot im Kanal allein reicht also nicht: viele Neue
sind nach Stunden wieder weg, und jede davon wäre eine Karteileiche im Kader.

### 5. Nicht gefahrene Spielerinnen

- **Gar nicht in der Rangliste**: `score` 0, `points` 0. Kommt regelmäßig vor, ist kein
  Fehler — nicht lange suchen, eintragen und in der Antwort erwähnen.
- **In der Liste, aber Score „--"**: eingeloggt, aber nicht gefahren → `score` 0,
  `points` 0, `checkin` 1.

`absent` weglassen, wenn es dafür keinen konkreten Beleg gibt: dann leitet
`matchscore` es aus den Abwesenheitsdaten der Spielerin ab. Nur setzen, wenn das Video
oder der Auftrag es hergibt.

### 5a. Unklarheiten über einzelne Spieler: die drei Kanäle

Drei Kanäle auf dem prod-Server erklären, was das Video nicht erklären kann:

| Kanal | ID | Beantwortet |
|---|---|---|
| teambeitritt | `1035131140144635986` | Ist der unbekannte Name neu? Seit wann, mit welcher Garage Power? (meist Screenshots) |
| team-verlassen | `1096693910555861013` | Ist die Fehlende gegangen oder rausgeworfen worden? |
| verhindert | `1027871354801893387` | Hat sich die Fehlende abgemeldet? |

```bash
hcr2-prod read --channel <id> --since <matchstart minus ein paar Tage>
```

**Nur bei einer konkreten Unklarheit über einzelne Spieler lesen**, also bei einer nicht
zuzuordnenden Zeile oder einer unerklärten `[Not in standings]`-Meldung — und dann nur den
Kanal, der die Frage beantwortet. Geht alles auf, bleiben sie zu: nicht vorsorglich
durchsehen, nicht zusammenfassen, keinen Kaderabgleich daraus machen (dafür ist
[[player-video]] da).

- **Nur lesen, nie dort posten.**
- Beiträge sind Hinweise, kein Beweis: nicht jeder Abgang wird gemeldet. Bleibt es
  unklar, den Nutzer fragen.
- Was daraus folgt (deaktivieren, Abwesenheit eintragen, anlegen), mit Beleg vorschlagen
  und erst nach Bestätigung schreiben. Gekickte bekommen keine 0/0-Zeile.
- Immer über `hcr2-prod`, auch bei einer Auswertung in dev: die Kanäle gibt es nur dort. Bei
  `403 Missing Access` fehlen dem Bot die Leserechte — melden, nicht umgehen.

### 6. Ergebnisse schreiben

`tmp/video/<id>/results.json`:

```json
{
  "match_id": 799,
  "event": "Nitro Strings Attached",
  "opponent": "TEAM CANADA",
  "score_ladys": 1508,
  "score_opponent": 3010,
  "entries": [
    {"pid": 89, "rank": 1, "name": "G|Turbo|PL", "score": 43635, "points": 262},
    {"pid": 50, "score": 0, "points": 0, "checkin": 1, "note": "hieß im Video PAX - 7"}
  ],
  "last_in_event": true,
  "next_event": "White Knuckle"
}
```

**`last_in_event` ist Pflicht** — `video apply` verweigert eine Endstands-Lesung ohne,
und `--force` hilft nicht, denn es ist keine Lesefrage: die Antwort gibt es immer.
Sie entscheidet, ob das interne Battle des Events vorbei ist und ob das nächste Event
samt Auslosung angelegt wird.

- **Läuft die Aufnahme über das Ende hinaus** und zeigt einen neuen Eventnamen, ist das
  die Antwort: dem Nutzer vorschlagen („Sieht nach dem letzten Match aus, das neue Event
  heißt ‚X' — stimmt das?"). Bestätigen lassen, nicht selbst entscheiden.
- **Sonst fragen**: „War das das letzte Match im Teamevent?" — und bei Ja: „Wie heißt
  das neue Event?"
- `true` braucht `next_event` (den Namen so, wie ihn das Spiel zeigt). `false`: das Feld
  weglassen.

Alle Kaderspielerinnen aufnehmen, auch die mit 0/0.

**`name` ist wichtig und wird oft vergessen:** dort kommt der Name **wie im Video**
hinein, nicht der aus der DB — inklusive Sonderzeichen und Emoji. Genau aus dem
Vergleich der beiden baut `video apply` seine Umbenennungs-Vorschläge. Ohne `name`
fällt diese Prüfung still aus. `rank` ist optional, hilft aber beim Nachschlagen.

### 7. Gegenprobe und Übernahme

```bash
HCR2 video apply --match <id> --file tmp/video/<id>/results.json --dry-run
```

Für prod heißt das ausgeschrieben (nach jeder Änderung an der Datei erneut `put`):

```bash
hcr2-prod put tmp/video/<id>/results.json results-<id>.json
hcr2-prod cli video apply --match <id> --file @results-<id>.json --dry-run
```

`apply` schreibt nur, wenn **beide** Proben halten:

1. **Punktsumme** — die Summe der Points muss exakt der Power-Ladys-Teamsumme aus dem
   Videokopf entsprechen. Schlägt das fehl, ist eine Zeile übersehen oder falsch gelesen
   → zurück zu Schritt 3.
2. **Gegnername** — `opponent` aus dem Video muss zum Gegner des Matches passen.
   Groß-/Kleinschreibung, Leerzeichen, Akzente und Emoji werden dabei ignoriert, ein im
   Video abgeschnittener Name ebenfalls toleriert. Schlägt es trotzdem fehl, ist es das
   falsche Video oder die falsche Match-ID → **nicht** überschreiben, sondern klären.

`--force` degradiert beide Proben zu Warnungen. Nur benutzen, wenn Kopfsumme oder
Teamname wirklich unlesbar waren — und dann im Text sagen, welche Probe ausgefallen ist.

Die Vorschautabelle und alle ⚠️-Zeilen dem Nutzer zeigen, **auf Bestätigung warten**,
dann erst:

```bash
HCR2 video apply --match <id> --file tmp/video/<id>/results.json
```

**Bei `last_in_event: true` tut `apply` danach noch drei Dinge** und meldet jedes in
einer eigenen Zeile: das Event als beendet markieren (`🏁`), das nächste Event in der
Folgewoche anlegen (`🆕`, oder `♻️`, wenn es schon da war), und dessen Battle auslosen
(`⚔️`). Die Vorschau mit `--dry-run` sagt vorher, was passieren würde.

- `⚠️ The recording names the next event …, the database has …`: das Event war schon
  angelegt, unter anderem Namen. Den vorgeschlagenen `teamevent edit`-Befehl zeigen,
  **nicht** selbst ausführen.
- `No battle … only N eligible`: kein Fehler, einfach zu wenige Teilnehmer.
- Ein `false` auf einem Match, das vorher als letztes galt, öffnet das Event wieder
  (`ℹ️ … is open again`) — so lässt sich eine falsche Antwort zurücknehmen. Das schon
  angelegte Folge-Event und dessen Auslosung bleiben dabei stehen.

### 8. Auffälligkeiten durchgehen

Unter der Tabelle steht ein `🔎`-Block mit allem, was nicht zusammenpasst. Der blockiert
nichts — er ist die eigentliche Rückmeldung an den Nutzer. **Nie einfach durchwinken**,
sondern jeden Punkt einordnen:

| Art | Was er bedeutet | Was du tun sollst |
|---|---|---|
| `[Opponent]` / `[Name]` | Video und DB schreiben denselben Namen anders | Vorgeschlagenen Befehl zeigen, **nicht** selbst ausführen. Bei Sonderzeichen erst transliterieren (£ → J, π → n) und den Befehl entsprechend anpassen. |
| `[Not in standings]` | Kaderspielerin ist nicht gefahren und nicht als abwesend eingetragen | Hervorheben, besonders bei jemandem mit hohem letzten Score — das ist oft der Hinweis auf einen Kaderwechsel oder eine vergessene Abwesenheit. Vor dem Nachfragen in `team-verlassen` und `verhindert` nachsehen (Schritt 5a). |
| `[Away]` | Nicht gefahren, aber als abwesend eingetragen | Nur erwähnen, das ist der Normalfall. |
| `[Joined late]` | Kaderspielerin kam erst nach dem Matchstart ins Team und konnte gar nicht teilnehmen | Als erklärt abhaken. **Keine** 0/0-Zeile für sie schreiben — ab dem Folgematch wird Teilnahme aber erwartet. |
| `[Score]` | Score weicht stark vom eigenen Schnitt ab, gemessen an der Verschiebung des ganzen Teams | Prüfen, ob du dich verlesen hast: die Zeile im Frame nochmal ansehen. Erst wenn die Zahl stimmt, ist es ein echter Einbruch. |

Was der Block **nicht** kann: eine Zeile finden, die du komplett übersehen hast — dafür
ist die Punktsummen-Probe da. Und eine falsche Zuordnung zwischen zwei Kaderspielerinnen
bemerkt er nur, wenn dabei ein Score-Ausreißer entsteht.

### 9. Rückmeldung

Kurz auflisten: unsichere Zuordnungen, 0/0-Fälle, und ob beide Gegenproben sauber waren.
Danach die Auffälligkeiten aus Schritt 8 mit deiner Einschätzung.

### 10. Siegerpodest posten

Nach jedem eingetragenen Match geht das Siegerpodest in den Podest-Kanal. Das ist ein
**eigener Bildschirm** in derselben Aufnahme, nicht der Endergebnis-Screen: oben Event,
beide Teamnamen mit Summen und das `WINNER!`-Abzeichen, darunter die Top 3 **beider**
Mannschaften nebeneinander, unten die Figuren auf ihren Podesten und
`TOUCH TO CONTINUE`.

Er steht **zwischen** dem ersten Aufschlagen der Endergebnisliste und den
Belohnungsbildschirmen und ist nur wenige Sekunden lang zu sehen. Ihn im Kontaktbogen
zu suchen ist billiger, als Frames einzeln zu öffnen:

```bash
ffmpeg -i "tmp/video/<id>/frames/frame_%04d.jpg" -vf "scale=320:-2,tile=5x8" -frames:v 1 kontakt.jpg
```

(Pfad zu ffmpeg über `resolve_ffmpeg()`, siehe Schritt 1.) Der Podest-Frame ist im
Kontaktbogen sofort zu erkennen. Dann genau diesen Zeitpunkt in voller Auflösung
nachschneiden — die Frames aus Schritt 1 sind zum Lesen heruntergerechnet und für
einen Post zu grob:

```bash
python3 hcr2.py video frames --match <id> --start 00:00:09 --duration 1 --fps 1 --width 0
```

Das **überschreibt die Frames aus Schritt 1**, also erst machen, wenn die Lesung steht.

- **Das Bild vor dem Posten mit dem Read-Tool ansehen.** Baut sich das Podest noch auf
  (Figuren fehlen, Countdown statt `TOUCH TO CONTINUE`), ist es eine Sekunde zu früh.
- **Nicht zuschneiden, außer der Nutzer will es.** `--crop` rechnet in den Pixeln der
  Aufnahme, und die hängen am Gerät (hier 1170×2532, hochkant gedreht). Ein fester
  Crop stimmt beim nächsten Handy nicht mehr.

Posten:

```bash
POST --channel podium \
    --image tmp/video/<id>/frames/frame_0001.jpg \
    --skip-if-image-since <matchende> --dry-run
```

(Nach dem Nachschneiden oben liegt dort genau ein Frame, deshalb `frame_0001.jpg`.)

**`--skip-if-image-since` gehört immer dazu.** Das Podest postet meistens schon von
Hand, wer die Aufnahme gemacht hat; ein zweites Bild ist nur Rauschen. Mit dem
Matchende schaut das Skript vorher in den Kanal und meldet
`⏭️ … already posted a picture …`, wenn dort seit dem Ende schon eines liegt — dann
wird **nichts** gesendet, und das ist kein Fehler. **Sieh dir das gefundene Bild
trotzdem an** (`READ --channel podium --json` liefert die
Anhang-URL): stehen dort Event und Gegner dieses Matches?

**Matchende = `Start` aus `match show --id <id>` + 2 Tage**, nicht das Startdatum. Ein
Match läuft zwei Tage, das Podest entsteht erst am Ende — und das Ende des
*vorigen* Matches ist genau der Start dieses. Mit dem Startdatum fällt das Podest
des Vormatchs ins Fenster und dieses wird fälschlich übersprungen (so geschehen bei
Match 822: das Bild vom 25.09. war Thrust Issues/Match 821). Die Beschriftung der
Hand-Posts („25. September 2026") ist der Tag des Endes, nicht des Starts. Kann es den Verlauf nicht lesen
(fehlende Berechtigung), bricht es mit ❌ ab statt zu posten: „konnte nicht nachsehen"
ist kein „da ist keins".

**Dieselbe Umgebung wie beim Eintragen**: in dev eingetragen → in dev posten. dev und prod
sind verschiedene Server, und ein Post lässt sich nicht zurückholen. Für prod das Bild
vorher in die Ablage: `hcr2-prod put tmp/video/<id>/frames/frame_0001.jpg podest-<id>.jpg`,
dann `--image @podest-<id>.jpg`. Erst `--dry-run` zeigen, das Bild zeigen, **auf Bestätigung warten**, dann
ohne `--dry-run` senden. Eine Bildunterschrift ist optional (`--text`), üblich ist keine
— der Recap-Text aus Schritt 11 steht ohnehin woanders.

### 10a. Tabellenstand und Matchpunkte unter das Podest

Direkt unter das Podestfoto gehen in denselben Kanal **zwei** Textnachrichten, genau
das, was der Bot auf `.stats` und `.x <id>` antworten würde:

| Bot | CLI | Inhalt |
|---|---|---|
| `.stats` | `HCR2 stats perf <season>` | aktueller Tabellenstand der Saison |
| `.x <id>` | `HCR2 matchscore list-short --match <id>` | Score und Punkte dieses Matches |

**Die Saison immer ausdrücklich mitgeben**, und zwar die aus `match show --id <id>`.
`.stats` ohne Zahl nimmt die Saison nach Kalender, und die kann schon weiter sein als
die des Matches — wer am 1. ein Match vom Vormonat nachträgt, bekäme sonst die neue,
noch leere Saison (`⚠️ No match scores found.`).

**Die Saison folgt dem Startmonat, nicht dem Team-Event.** Ein Event kann über die
Saisongrenze laufen: Match 824 war das dritte Light-the-Fuse-Match nach 822/823 aus
Saison 65, startete aber am 01.10. und gehört zu Saison 66. Das Datum, das `match add`
ableitet, nicht von Hand auf den Vormonat ziehen.

**Ausnahme: nach dem ersten Match einer Saison geht nur `.x` raus.** Ein Tabellenstand
über ein einziges Match sagt nichts. Ob es das erste ist, zeigt
`HCR2 match list --season <season>` (`📊 1 matches in Season …`).

Beide Ausgaben in je eine Datei schreiben, jeweils in einen Codeblock eingefasst
(```` ``` ```` davor und danach). Discord-Clients richten Tabellen sonst nicht aus,
und der Bot postet sie genauso:

```bash
{ echo '```'; HCR2 stats perf <season>; echo '```'; } > tmp/video/<id>/stats.md
{ echo '```'; HCR2 matchscore list-short --match <id>; echo '```'; } > tmp/video/<id>/scores.md
POST --channel podium --file tmp/video/<id>/stats.md --dry-run
POST --channel podium --file tmp/video/<id>/scores.md --dry-run
```

- **Zwei Nachrichten, nicht eine mit `--split`.** Zusammen sind es ~3100 Zeichen
  (S65: 1454 + 1637), jede für sich passt unter 2000. `--split` schneidet nur an
  Zeilengrenzen und würde den Codeblock mitten in der Tabelle aufbrechen. Ist eine der
  beiden Dateien allein länger als 1990 Zeichen, melden statt splitten.
- **Reihenfolge: Podest, dann Tabelle, dann Matchpunkte.** Die Texte gehören unter das
  Bild, also erst senden, wenn das Podest steht.
- **Auch wenn das Podest übersprungen wurde** (`⏭️ already posted a picture`), weil es
  schon von Hand gepostet ist: die Tabellen kommen trotzdem darunter, denn die postet
  niemand von Hand. Vorher mit `READ --channel podium --since <matchende>` prüfen, dass dort nicht schon `Match <id> –` steht. Für
  Textnachrichten gibt es keine eingebaute Doppelpost-Sperre.
- Wie beim Bild: `--dry-run` zeigen, **auf Bestätigung warten**, dann senden. Eine
  Bestätigung für Bild und beide Texte zusammen reicht.

### 11. Recap in den Teamchat

In den internen Teamchat geht ein kurzer, **positiver** Text zum Match. Die Zahlen dafür
kommen aus der DB, nicht aus dem Video und nicht aus dem Gedächtnis:

```bash
HCR2 match recap --id <id>
```

Das Faktenblatt (englisch) liefert Ergebnis und Abstand, Teilnahme, das Treppchen samt
der Angabe **wie oft die drei sonst dort stehen**, Steigerungen gegen die eigene Form
(das Tempo des ganzen Teams ist herausgerechnet), persönliche Bestleistungen, den
Verlauf des Team-Events und frühere Begegnungen mit dem Gegner. `--json` gibt dasselbe
maschinenlesbar.

**Den Text schreibst du, nicht der Befehl** — er soll sich jedes Mal anders lesen. Was
dabei gilt:

- **Nur was im Faktenblatt steht.** Keine Zahl schätzen, keine Steigerung behaupten, die
  dort nicht auftaucht. „Alle sind gefahren" nur, wenn das Blatt es sagt.
- **Keine Namen von Fehlenden, keine Kritik, kein „leider".** Der Kanal ist der
  Teamchat; wer nicht gefahren ist, wird dort nicht benannt — dafür gibt es
  `stats broom` im Leader-Channel. Auch bei einer Niederlage bleibt der Ton positiv:
  knapper Ausgang, starke Einzelleistungen, der Verlauf im Event.
- **Das Treppchen kommt vor, aber gewichtet.** Wer selten oder zum ersten Mal oben
  steht (`<- say this`), bekommt den eigenen Satz — steht dabei `match N for her`, ist
  *das* die Geschichte („Platz 3 in ihrem vierten Match"). Die anderen beiden werden mit
  Namen und Score genannt, mehr nicht. Das ist der Kern des Postings: Lob wird wertlos,
  wenn es jedes Mal dieselbe Person trifft.
- **Kein Geschlecht zuschreiben.** Das Team heißt Power Ladys, es fahren aber auch
  Männer mit, und in der DB steht dazu nichts — jedes „sie" und jedes „ihr" wäre
  geraten. Das Faktenblatt sagt deshalb „the player" und „their", und im Deutschen
  hängt es an drei Stellen:
  - **Possessivpronomen**: nicht „ihren Schnitt", sondern „den eigenen Schnitt"; nicht
    „in ihrem vierten Match", sondern „erst das vierte Match".
  - **Personalpronomen**: den Namen wiederholen oder den Satz umbauen — „Der Moment des
    Abends gehört X" statt „sie hat …".
  - **Bezeichnungen**: kein „die Neue", „der Neuzugang", „die Fahrerin"; „neu im Team"
    oder „ganz vorne" sagt dasselbe.

  „Ladys" bleibt als Kurzform des **Teamnamens** erlaubt und meint alle — so redet die
  Leitung auch im Channel (dieselbe Regel wie in `stats broom`).
- **Keine Etiketten für Personen.** „Das vertraute Duo", „die üblichen Verdächtigen",
  „wie immer ganz oben" — solche Wendungen beschreiben nicht die Leistung, sondern
  hängen jemandem ein Schild um, und das kann im Teamchat als Spitze ankommen. `regular`
  im Faktenblatt ist eine Aussage über die *Liste*, keine Vokabel für den Text: Name,
  Zahl, fertig. Dasselbe gilt für Vergleiche zwischen zwei Ladys.
- **Ein bis zwei Namen aus „Not named in a recap for 30 days"** (`💬`). Dort stehen
  Ladys, die seit 30 Tagen in keinem Recap vorkamen und diesmal gefahren sind — die,
  die nie genannt wurden, zuerst, bei Gleichstand der niedrigere Score. Ziel der
  Teamleitung: über einen Monat soll fast jede einmal genannt werden, auch wenn es
  fürs Treppchen nicht reicht. Gelobt wird mit dem **Aufhänger, der dabeisteht**
  („über dem eigenen Schnitt", „31 Matches am Stück dabei") und mit nichts anderem;
  wer dort keinen hat, wird diesmal nicht genannt. Nicht von oben abschreiben, sondern
  einen Satz draus machen, der zum Rest passt — und nicht als „auch mal erwähnt"
  markieren, das wäre ein Trostpreis.
- **Eine bis drei Steigerungen**, mit absoluten Scores statt Prozenten. Steht bei einer
  ein großer Abstand unter dem Match-Median dabei, ist es eine Erholung und keine
  Spitzenleistung — dann entsprechend formulieren.
- **Alte Zahlen nur, wenn sie etwas sagen.** Eine Bestleistung, eine Serie im Event, ein
  Gegner, gegen den man zuletzt verloren hatte. Sonst weglassen. Score-**Summen** nur
  innerhalb desselben Team-Events vergleichen — andere Strecken, andere Größenordnung.
- **Nichts zum internen Battle.** Der Stand hat einen eigenen Kanal (Schritt 12); im
  Teamchat stünde er doppelt.
- **Kurz und abwechselnd.** Vier bis acht Sätze, unter 1200 Zeichen, kein Codeblock
  (wird am Handy gelesen). Nicht jedes Mal mit dem Ergebnis anfangen — mal mit einer
  Person, mal mit dem Event, mal mit dem Endspurt.

Text in eine Datei schreiben und von dort posten, damit der Nutzer ihn vorher liest:

```bash
POST --channel teamchat \
    --file tmp/video/<id>/recap.md --dry-run
```

Wieder: Text zeigen, **auf Bestätigung warten**, dann ohne `--dry-run`. Wenn der Nutzer
etwas anders haben will, wird der Text geändert und nicht nachträglich ein zweiter Post
hinterhergeschickt.

**Nach dem Senden vermerken, wer genannt wurde** — alle Namen aus dem Text, auch das
Treppchen und die Steigerungen, nicht nur die aus dem `💬`-Block. Die ids stehen im
Faktenblatt hinter jedem Namen (`#89`):

```bash
HCR2 match recap --id <id> --praised 89,433,449,675
```

Erst **nach** dem echten Post, nicht nach `--dry-run`: ein verworfener Entwurf soll
niemanden als „schon gelobt" zählen. Eine id, die nicht in diesem Match steht, lehnt der
Befehl ab und schreibt dann gar nichts. Doppelt vermerken schadet nicht. Gelesen wird
das im nächsten Recap; es gehört in dieselbe DB wie die Matchscores, also in prod.

### 12. Battle-Stand in den Battle-Kanal

Nach jedem Match geht der Stand des internen Battles in den Battle-Kanal, **nicht** in den
Teamchat:

```bash
HCR2 battle show --match <id> --discord > tmp/video/<id>/battle.md
POST --channel battle --file tmp/video/<id>/battle.md --dry-run
```

- Steht in der Datei `ℹ️ No battle …`, wurde für das Event nichts ausgelost: nichts
  posten, kurz erwähnen.
- Der Text ist fertig formatiert, nicht umschreiben und nichts dazuschreiben. Nach dem
  letzten Match des Events steht dort von selbst `Endstand 🏆` samt Sieger.
- Ist er länger als 2000 Zeichen, `--split` dazunehmen; hier gibt es keinen Codeblock,
  der dabei zerbrechen könnte.

**Nach dem letzten Match eines Events danach die neuen Teams**, als eigene Nachricht. Die
Event-ID steht in der `⚔️`-Zeile von `video apply`, sonst in `HCR2 battle list`:

```bash
HCR2 battle announce --event <n> > tmp/video/<id>/teams.md
POST --channel battle --file tmp/video/<id>/teams.md --dry-run
```

Nicht umschreiben: der Post lässt absichtlich alles weg, was Leute reiht. Vorher mit
`READ --channel battle --limit 10` prüfen, dass Stand oder Teams nicht schon dort stehen,
z. B. über `.battle start`.

Wie immer: zeigen, **auf Bestätigung warten**, dann ohne `--dry-run`. Eine Bestätigung für
Recap und Battle zusammen reicht.

## Modus Zwischenstand (die Uhr läuft noch)

Einstieg auch direkt über [[zwischenstand]] — das Skill enthält nur die Weiche und
verweist für alles Weitere hierher.

Zweck: **jetzt** noch etwas bewegen können — wer ist noch nicht gefahren, wer hängt
weit hinter ihrem eigenen Score aus einem früheren Match desselben Events, und wen kann
man loben. Es wird **nichts** in die DB geschrieben.

Schritte 1–5 sind identisch (Frames, Kader, Lesen, Zuordnen, Nicht-Gefahrene). Dazu:

- Das Video heißt hier üblicherweise `<id>-tmp.mp4` und liegt im selben S-Ordner.
  `--file` setzen, sonst greift der Kandidat, den `select_candidate` für den neuesten
  hält.
- **Gibt es das Match noch nicht**, geht `video frames` trotzdem: `--season <n>` sagt,
  in welchem Ordner gesucht wird. Erst aus dem Videokopf kommen Event und Gegner, dann
  `match add` vorschlagen — nur Match, **keine Ergebnisse**, und **ohne `--start`**:
  das Datum leitet sich selbst ab, eine Rückfrage danach ist überflüssig.
- Eine Zeile, die sich **nicht** zuordnen lässt (Name im Video, nicht im Kader), mit
  `"pid": 0` und `name` aufnehmen statt weglassen. Sie erscheint dann als Warnung; wird
  sie weggelassen, landet die Spielerin, zu der sie gehört, fälschlich unter „noch nicht
  gefahren". Ob Umbenennung oder Neuzugang, klärt [[player-video]] oder die Teamleitung.

### 6b. Lesung schreiben

Gleiche Datei wie beim Endstand, nach `tmp/video/<id>/interim.json`, plus **ein Feld
mehr**:

```json
{"match_id": 810, "time_left": "16h07m", "score_ladys": 589, "...": "..."}
```

`time_left` ist der Countdown aus dem Kopf und **Pflicht**: er ist der Beweis, dass das
Match noch lief. `video apply` verweigert eine Lesung mit `time_left` als Ergebnis, und
`video interim` fragt ohne ihn nach, ob das nicht doch der Endstand war.

Die Punktsumme muss auch hier der Kopfsumme entsprechen — an einem echten Zwischenstand
geprüft: 46 gefahrene Zeilen ergaben exakt die 589 aus dem Kopf. Stimmt sie nicht, fehlt
eine Zeile.

### 7b. Bericht erzeugen

```bash
HCR2 video interim --match <id> --file tmp/video/<id>/interim.json
```

Der Bericht ist deutsch, postfertig und **bewusst kurz** (~800 Zeichen): noch nicht
gefahren, „wirkt abgebrochen", „Luft nach oben", „Steigerungen", „Neu im Team". Die
Wertungslisten zeigen **absolute Scores** statt Prozenten — die Leitung soll handeln,
nicht rechnen — und sind gekürzt: „wirkt abgebrochen" auf **drei Namen** plus Restzähler,
„Steigerungen" auf drei ohne, **„Luft nach oben" auf fünf und ohne Restzähler**, weil das
die Liste ist, auf die die Leitung tatsächlich zugeht. „Neu im Team" listet **alle**
in ihren ersten drei Matches, gefahren oder nicht.

- **Ab dem zweiten Match eines Events** ist der Maßstab der eigene Score aus dem ersten
  Match des Events — gleiche Strecken. Im ersten Match gibt es den nicht, dann zählt der
  eigene Schnitt, und sinnvoll sind dort nur „nicht gefahren" und „wirkt abgebrochen".
- Jede Prozentzahl ist **gegen das Tempo des Teams** gerechnet, nicht gegen 100 %.
  Deshalb heißt „67 %" nicht „schlechter als früher", sondern „weiter zurück als der
  Rest gerade steht" — mitten im Match kann das auch heißen: sie fährt noch.
- **Nicht als Vorwurf weitergeben.** „Noch nicht gefahren" ist eine Erinnerung, solange
  die Uhr läuft.

Die Ausgabe mit `> tmp/video/<id>/interim.md` in eine Datei leiten und mit
`POST --channel birthday --file tmp/video/<id>/interim.md` posten (Leader-Chat), erst mit
`--dry-run`.

### 8b. Video wieder wegräumen

Die `-tmp`-Aufnahme ist Wegwerfware:

```bash
python3 hcr2.py video interim --match <id> --cleanup [--video <name>] [--season <n>]
```

Immer lokal, auch bei prod: Nextcloud ist gemeinsam, und die Frames liegen hier.

Löscht sie auf Nextcloud und die lokalen Frames. Eine Datei, die exakt `<id>.mp4` heißt,
wird **nicht** gelöscht — das ist die Endstandsaufnahme.

Das Aufräumen hängt **nicht** am Lesen: der Befehl geht auch ohne `interim.json` durch,
also auch dann, wenn du es Tage später nachholst. Nur wenn du eine Lesung mit `--file`
benennst, muss sie da sein.

## Grenzen

- **dev ist die Spielwiese, prod die echte Team-Datenbank.** Vor dem Schreiben sagen, in
  welche der beiden es geht.
- **dev-Daten sind flüchtig.** Der Owner spielt prod → dev zurück; was nur in dev
  eingetragen wurde, ist danach weg. Die `results.json` ist umgebungsunabhängig und lässt
  sich danach mit `hcr2-prod put` und `hcr2-prod cli video apply` auch in prod anwenden,
  ohne das Video neu zu lesen.
- Den Kader immer aus der Umgebung holen, in die geschrieben wird. Passen die Spieler-IDs
  in dev nicht (dev älter als prod, neue Mitglieder fehlen), melden statt raten.
- Das Video bleibt in `tmp/video/<id>/` liegen (gitignored) und wird auf Nextcloud
  **nicht** gelöscht — anders als beim `sheet player import`.
