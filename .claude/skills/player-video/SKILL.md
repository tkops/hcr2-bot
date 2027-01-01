---
name: player-video
description: Die PLTE-Spielerliste aus dem Team-Infos-Video (Ladys.mp4) aktualisieren - Garage Power, Namen, Zu- und Abgänge. Nutzen, wenn der Kader abgeglichen werden soll, egal wie formuliert ("/player-video", "Ladys.mp4 ist hochgeladen", "Kader aktualisieren", "neue Spielerliste", "Garage Power aktualisieren", "wer ist neu im Team"). Nicht verwechseln mit [[match-video]] (Ergebnisse eines Matches, Endstand) oder [[chest-video]] (Wochen-Truhe).
---

# Kader aus dem Team-Video aktualisieren

Liest den Team-Infos-Screen aus `Ladys.mp4` und gleicht die aktive PLTE-Liste damit ab:
Garage Power, Namen, neue Mitglieder, Abgänge.

Die eine Sache, die du **nie allein entscheidest**: ob ein unbekannter Name eine neue
Spielerin ist oder jemand, der schon einmal da war. In der DB stehen über 600 ehemalige
Spielerinnen. Bei jedem Zugang fragst du nach — siehe Schritt 5.

**dev oder prod?** Ohne Zusatz im Auftrag ist **dev** gemeint. `HCR2`, `POST` und `READ` unten
sind Kürzel, keine Kommandos: was sie in dev und prod heißen und wie Dateien nach prod
kommen (`hcr2-prod put`, dann `@name`), steht in `CLAUDE.md` unter „dev oder prod:
`hcr2-prod`". Ausgeschriebene `python3 hcr2.py video …`-Befehle laufen immer lokal.

## Ablauf

### 1. Frames erzeugen

```bash
python3 hcr2.py video player frames
```

Holt `Ladys.mp4` aus `Power-Ladys-Scores/Ladys/` (dort liegt auch `Ladys.xlsx`) nach
`tmp/video/team/` und schneidet mit 1 fps. Bei `❌ ffmpeg not found` gilt derselbe
Hinweis wie bei [[match-video]]: `pip3 install --user imageio-ffmpeg`.

### 2. Frames lesen

`tmp/video/team/frames/frame_*.jpg` der Reihe nach. Aufbau einer Zeile:

```
Platz | Avatar | Flagge + Name | Online-Status | Rolle | Helm | ⚡ Garage Power
```

- **Garage Power** ist die Zahl hinter dem gelben Blitz, rechts außen (z. B. `15 354`).
- **Rolle**: `ANFÜHRER` oder `2. ANFÜHRER`, sonst leer.
- Der Online-Status (`OFFLINE`, `HAUPTMENÜ`, `TEAM-EVENT`) ist eine Momentaufnahme und
  wird **nicht** übernommen.
- Im Kopf steht die **Mitgliederzahl** (`49/50`). Die ist die Vollständigkeitsprobe.

Plätze lückenlos protokollieren. Der Screen zeigt 5–7 Zeilen, die Liste scrollt ~2,7
Plätze pro Frame — jeden zweiten Frame lesen reicht meist, aber die Platznummern
müssen am Ende ohne Lücke von 1 bis zum letzten durchlaufen.

### 3. Namen transliterieren

Namen kommen **so in die Datei, wie sie in der DB stehen sollen** — auf einer deutschen
Tastatur eingebbar. Umlaute und ß bleiben, alles andere wird ersetzt:

| Video | Datei |
|---|---|
| `£@π` | `J@n` |
| `PŁ\|J@n⟫` | `PL\|J@n` |
| `PL💎Mr.Ĺ` | `PL Mr.L` |
| `Tzóli🍀🦉` | `Tzoli` |
| `Fox 🦊` | `Fox` |
| `Chris🇺🇦` | `Chris` |
| `PL\|¹HP\|AL` | `PL\|1HP\|AL` |

Den rohen Videonamen in `video_name` mitschreiben. `video player apply` **weist die
Datei ab**, wenn ein Name nicht tippbare Zeichen enthält — das ist kein Vorschlag,
sondern eine Abbruchbedingung.

Orientiere dich beim Transliterieren am bestehenden DB-Namen: steht dort schon `Tzoli`,
ist das die richtige Schreibweise, nicht deine eigene Erfindung.

### 4. Datei schreiben

`tmp/video/team/roster.json`:

```json
{
  "team": "Power-Ladys💎TE",
  "member_count": 49,
  "players": [
    {"rank": 1, "name": "G|Turbo|PL", "garage_power": 15354, "leader": 1},
    {"rank": 39, "name": "J@n", "video_name": "£@π", "garage_power": 10933, "pid": 675}
  ]
}
```

`pid` nur setzen, wenn der Name so weit vom DB-Namen weg ist, dass der Abgleich ihn
nicht findet. Sonst weglassen — der Code ordnet über den normalisierten Namen zu.

### 5. Zugänge klären — hier fragst du

```bash
HCR2 video player apply --dry-run
```

Bleibt ein Name übrig, meldet der Befehl ihn als offene Entscheidung und zeigt
Kandidaten. **Ganz oben stehen immer die Spielerinnen, die im Video fehlen** — ein
Abgang plus ein Zugang ist meistens dieselbe Person unter neuem Namen, und nicht zwei
unabhängige Vorgänge.

Für **jeden** Zugang den Nutzer fragen, mit dem, was du weißt:

- der neue Name und seine Garage Power,
- wer im Video fehlt (Name, ID, GP) — der wahrscheinlichste Treffer,
- die Namensähnlichkeit und ob die Garage Power zusammenpasst,
- dein eigener Verdacht, aber als Frage, nicht als Feststellung.

Der Nutzer kennt die Leute; du kennst nur die Zahlen. Bei Unsicherheit hilft
`HCR2 player grep <name>`. Ist eine Zuordnung geklärt, in die Zeile
schreiben:

```json
{"name": "Bisa", "garage_power": 10401, "reactivate": 542}   // war schon da
{"name": "Mischa", "garage_power": 10891, "new": true}       // wirklich neu
```

`reactivate` auf eine **aktive** Spielerin ist erlaubt und der Normalfall bei einer
Umbenennung: daraus wird eine Umbenennung plus GP-Update, und die Deaktivierung
entfällt.

### 6. Übernehmen

Erst wenn keine Entscheidung mehr offen ist:

```bash
HCR2 video player apply --dry-run    # Plan zeigen
HCR2 video player apply              # nach Bestätigung
```

Für prod nach jeder Änderung an der Datei zuerst ablegen, dann dieselben Befehle mit `@`:

```bash
hcr2-prod put tmp/video/team/roster.json roster.json
hcr2-prod cli video player apply --file @roster.json --dry-run
```

Der Plan zeigt `ADD`, `REACTIVATE`, `DEACTIVATE`, `RENAME`, `GP`. **Immer erst zeigen,
Bestätigung abwarten, dann schreiben.** Besonders die Deaktivierungen vorlesen — das
sind die Änderungen, die jemand aus dem Team nehmen.

## Was der Code abfängt

| Prüfung | Wirkung |
|---|---|
| Mitgliederzahl aus dem Kopf ≠ gelesene Zeilen | Abbruch — eine Zeile fehlt |
| Name mit nicht tippbaren Zeichen | Abbruch — erst transliterieren |
| Garage Power ≤ 0 oder > 50000 | Abbruch |
| Mehr als ein Viertel des Kaders würde deaktiviert | Abbruch — das ist eine unvollständige Lesung, kein Massenaustritt |
| Offener Zugang ohne `new`/`reactivate` | Abbruch |
| Garage Power gesunken | nur Hinweis — GP wächst normalerweise |
| Anführer-Rolle weicht ab | nur Hinweis, wird **nicht** geschrieben (`player edit --leader`) |

`--force` hebt die ersten Abbrüche zu Warnungen herab. Nur benutzen, wenn der Kopf
wirklich unlesbar war — nie, um eine unvollständige Lesung durchzudrücken.

## Grenzen

- Vor dem Übernehmen sagen, ob es nach dev oder prod geht.
- Der Screen zeigt keine Geburtstage, Discord-Namen oder Fahrzeuge — die bleiben
  unangetastet, dafür ist weiterhin `sheet player import` da.
- Ein Alias wird für neue Spielerinnen automatisch erzeugt, ebenso für Rückkehrerinnen
  ohne Alias (das sind fast alle Ehemaligen); er steht danach im Ergebnis.
- Scheitert eine Änderung, endet `apply` mit `❌ Roster update incomplete` und Exit-Code 1.
  Die übrigen Änderungen sind dann trotzdem geschrieben.
