# rbxcodes.online Automatisierung

Drei unabhängige GitHub-Actions-Workflows sammeln öffentliche Roblox-Daten für [rbxcodes.online](https://rbxcodes.online). Sie laufen mit Python 3 und der Standardbibliothek, schreiben JSON nach `data/` und committen nur, wenn sich eine Datei wirklich geändert hat.

Die Spielliste steht in `config/games-catalog.json` (31 kuratierte Spiele, 3.207 Spiele insgesamt). Jeder Lauf nimmt die kuratierten Spiele plus eine einstellbare Anzahl weiterer Katalogeinträge direkt dahinter. Es werden keine Codes, Update-Texte oder Besuchszahlen erfunden. Gleichzeitige Spielerzahlen (`playing`) werden nicht abgefragt und nicht gespeichert.

## Workflows

| Workflow | Datei | Zeitplan (UTC) | Skript | Ausgabe |
| --- | --- | --- | --- | --- |
| Roblox Codes Checker | `.github/workflows/codes-check.yml` | `17 */3 * * *` (alle 3 Stunden, Minute 17) | `scripts/check_codes.py` | `data/codes.json`, `data/codes-changelog.json` |
| Spielupdates und Live-Events | `.github/workflows/updates-and-events.yml` | `23 */4 * * *` (alle 4 Stunden, Minute 23) | `scripts/collect_updates_and_events.py` | `data/updates.json`, `data/live-events.json` |
| Monatliches Top-Ranking | `.github/workflows/monthly-ranking.yml` | `17 4 * * *` (täglich 04:17 UTC) | `scripts/collect_monthly_ranking.py` | `data/snapshots.json`, `data/monthly-top.json` |
| Trending Game Discovery | `.github/workflows/trending-game-discovery.yml` | `15 */3 * * *` (alle 3 Stunden, Minute 15) | `scripts/discover_trending_games.py` | `config/games-catalog.json`, `data/registry-slugs.json`, `data/games-slugs.json`, `data/codes.json` |
| Social X und Pinterest | `.github/workflows/social-x-pinterest.yml` | `0 10,17 * * *` (11:00 und 18:00 MEZ) | `scripts/social/run_x_pinterest.py` | `data/social-state/x_posted_codes.json` |
| Social TikTok | `.github/workflows/social-tiktok.yml` | `30 9,14,19 * * *` (10:30, 15:30 und 20:30 MEZ) | `scripts/social/run_tiktok.py` | `data/social-state/tiktok_posted_codes.json` |
| Social Instagram | `.github/workflows/social-instagram.yml` | `0 9,14,19 * * *` (10:00, 15:00 und 20:00 MEZ) | `scripts/social/run_instagram.py` | `data/social-state/instagram_posted_codes.json` |

Jeder Workflow hat zusätzlich `workflow_dispatch` und kann in GitHub von Hand gestartet werden. `permissions: contents: write` erlaubt den Commit zurück auf den Branch. Überlappende Läufe desselben Workflows warten nacheinander (`concurrency`), damit sich zwei Schreibvorgänge nicht überschreiben.

GitHub kann geplante Läufe um einige Minuten verzögern. Die Cron-Ausdrücke sind UTC.

## Codes

`scripts/check_codes.py` liest die öffentliche Spielbeschreibung über `https://games.roblox.com/v1/games?universeIds=...` (50 Universe-IDs pro Aufruf). Ein Code wird nur übernommen, wenn die Beschreibung ihn ausdrücklich nennt, zum Beispiel `Code: FREEPETS - a free pet`, `Use code STARTER for 100 coins` oder eine kurze Liste unter einer Überschrift wie `Active codes`. Beliebige Wörter aus dem Fließtext werden nicht zu Codes.

Optionale öffentliche RSS- oder Atom-Feeds stehen in `config/codes-sources.json`. Codes, die nur ein Feed nennt, bekommen den Status `unverified`. Codes aus der offiziellen Beschreibung sind `active`, oder `expired`, wenn die Quelle sie als abgelaufen kennzeichnet. Verschwindet ein zuvor gesehener Code aus einer Quelle, die in diesem Lauf erfolgreich geprüft wurde, bleibt er in `data/codes.json` und wechselt auf `expired`. Der Lauf trägt ihn einmalig in `data/codes-changelog.json` unter `removed` ein. Neu gefundene Codes stehen unter `discovered`.

Felder je Code: `gameSlug`, `gameName`, `universeId`, `code`, `reward` (leer, wenn die Quelle keine Belohnung nennt), `status` (`active`, `expired` oder `unverified`), `sourceUrl`, `firstSeenAt`, `lastCheckedAt`.

Viele Spiele schreiben in der Roblox-Beschreibung nur „Codes im Discord“, ohne den Code selbst. Dann bleibt `codes` leer. Das ist gewollt: es wird kein Code ergänzt, der nicht in der Quelle steht. Sobald eine Beschreibung oder ein aktivierter Feed einen Code nennt, erscheint er im nächsten Lauf.

Schlägt ein Request fehl, bleiben die Codes der betroffenen Spiele unverändert. Ein einzelner Fehler beendet den Lauf nicht.

### Feed hinzufügen

In `config/codes-sources.json` einen Eintrag in `feeds` setzen:

```json
{
  "name": "Beispiel",
  "url": "https://example.com/codes.xml",
  "enabled": true,
  "gameSlug": ""
}
```

`gameSlug` leer lassen, wenn der Feed mehrere Spiele mischt. Der Eintrag muss dann den Spielnamen oder den Slug aus dem Katalog enthalten, sonst wird er verworfen. Ist `gameSlug` gesetzt (zum Beispiel `blox-fruits`), gelten alle Codes dieses Feeds für dieses eine Spiel. `enabled` bleibt `false`, solange keine echte URL eingetragen ist.

`extraGames` ist die Anzahl zusätzlicher Katalogspiele hinter den 31 kuratierten. `batchSize` bleibt 50.

## Updates und Live-Events

`scripts/collect_updates_and_events.py` holt für dieselben Spiele Titel, Beschreibung und `updated` aus der Games-API sowie Icons von `https://thumbnails.roblox.com/v1/games/icons`.

`data/updates.json` ist ein nach `updatedAt` absteigend sortierter Feed. Ändert Roblox den Zeitstempel `updated`, gilt das als neues Update: `previousUpdatedAt` behält den alten Wert, `summary` kommt aus der Beschreibung. Steht dort ein Block unter `Update:`, `Changelog` oder `Patch notes`, wird nur dieser Block übernommen. Sonst steht der Anfang der Beschreibung selbst im Summary. Es wird kein Changelogtext dazugeschrieben.

Felder: `universeId`, `placeId`, `slug`, `name`, `updatedAt`, `previousUpdatedAt`, `summary`, `iconUrl`, `robloxUrl`, `rbxcodesUrl`.

`data/live-events.json` kommt von `https://apis.roblox.com/virtual-events/v1/universes/{universeId}/virtual-events`. Roblox markiert veröffentlichte Events oft als `active`, auch wenn sie schon vorbei sind. Der Collector behält nur Events, die jetzt laufen (`eventStatus: active`) oder noch bevorstehen (`eventStatus: upcoming`), sortiert nach `startTime`. Abgesagte, moderierte und unveröffentlichte Events entfallen. Schlägt ein Universe fehl, bleibt sein letzter Stand stehen; ein leeres, aber erfolgreiches Ergebnis entfernt abgelaufene Events dieses Spiels.

Felder: `eventId`, `universeId`, `slug`, `gameName`, `title`, `description`, `startTime`, `endTime`, `eventStatus`, `eventUrl`, `rbxcodesUrl`.

Umfang und Pausen stehen in `config/tracking.json` unter `updatesAndEvents` (`extraGames`, `batchSize`, `maxUpdates`, `requestPauseSeconds`).

## Monatsranking

`scripts/collect_monthly_ranking.py` speichert einmal täglich die öffentlichen `visits` der beobachteten Spiele in `data/snapshots.json`. Einträge, die älter als 45 Tage sind, werden gelöscht. Ein zweiter Lauf am selben UTC-Tag ersetzt den Snapshot dieses Tages.

`data/monthly-top.json` enthält die Top 50:

- Liegt mindestens 30 Tage Abstand zwischen dem neuesten Snapshot und einem älteren, ist `visitsGrowth` die Differenz zum letzten Snapshot, der mindestens 30 Tage zurückliegt. `growthBasis` ist `30-day`.
- Ist die Historie kürzer, aber es gibt zwei Tage, ist `visitsGrowth` die Differenz zwischen ältestem und neuestem Snapshot. `growthBasis` ist `available-delta`.
- Gibt es nur einen Snapshot, ist `visitsGrowth` `null` und die Sortierung folgt den Gesamtbesuchen. `growthBasis` ist `total-visits`.

`historyDays` am Spiel ist der echte Abstand in Tagen zwischen erstem und letztem Snapshot dieses Spiels. `historyDays` im Dokument ist der Abstand über das gesamte Archiv. `basis` und `basisNote` sagen, welche der drei Regeln die Liste benutzt. Nichts davon wird auf 30 Tage hochgerechnet.

Die Seite kann `monthly-top.json` für Tabelle und Kennzahlen nutzen und `snapshots.json` für einen Verlauf. `snapshots.json` speichert pro Tag nur Datum und `universeId -> visits`.

Umfang steht in `config/tracking.json` unter `monthlyRanking`.

## Seiten-URLs

`config/site.json` setzt die Links zurück auf die Website:

```json
{
  "siteBaseUrl": "https://rbxcodes.online",
  "gamePathTemplate": "/codes/{slug}"
}
```

`{slug}` wird durch den Slug aus dem Katalog ersetzt. Wenn die Spielseiten woanders liegen, reicht diese eine Zeile. Roblox-Links zeigen auf `https://www.roblox.com/games/{placeId}`, Event-Links auf `https://www.roblox.com/events/{eventId}`.

## Trending-Spiele

`scripts/discover_trending_games.py` sucht alle 3 Stunden nach schnell wachsenden Roblox-Spielen. Quellen sind die öffentlichen Endpunkte `explore-api/v1/get-sorts` (Top Trending, Up-and-Coming, Top Playing Now), `search-api/omni-search` und die Games-API für die offizielle Beschreibung. Es werden keine API-Schlüssel und keine bezahlten Dienste verwendet.

Ein Spiel wird nur übernommen, wenn die offizielle Beschreibung mindestens einen aktiven Code nennt und Universe-ID, Place-ID, Slug oder normalisierter Name noch nicht in `config/games-catalog.json`, `data/registry-slugs.json` oder `data/games-slugs.json` stehen. Spam-Namen wie Code-Hubs und UGC-Plätze werden verworfen. Pro Lauf werden bis zu 120 noch unbekannte Kandidaten geprüft, Code-Suchen zuerst, und höchstens 8 neue Spiele übernommen. Neue Einträge stehen direkt hinter den kuratierten Katalogspielen, damit der Codes-Checker sie im nächsten Lauf mitprüft. Schlägt eine Quelle fehl, läuft der Job mit den übrigen Quellen weiter.

## Lokal ausführen

Python 3.11 oder neuer. Es muss nichts installiert werden.

```bash
python -m unittest discover -s tests -v
python scripts/check_codes.py
python scripts/collect_updates_and_events.py
python scripts/collect_monthly_ranking.py
python scripts/discover_trending_games.py --dry-run
```

`--smoke` prüft nur die ersten zwei kuratierten Spiele gegen die echten APIs:

```bash
python scripts/check_codes.py --smoke
python scripts/collect_updates_and_events.py --smoke
python scripts/collect_monthly_ranking.py --smoke
```

`--root` zeigt auf ein anderes Verzeichnis mit `config/` und `data/`, falls ein Probelauf die JSON-Dateien im Repository nicht anfassen soll.

HTTP-Fehler, Timeouts und `429` werden mit Abstand wiederholt. Danach wird das betroffene Spiel übersprungen und der Lauf geht weiter.

## Tests

`python -m unittest discover -s tests -v` prüft ohne Netzwerk:

- Code-Erkennung, Belohnungen, abgelaufene Codes und dass Fließtext ohne Code leer bleibt
- Zusammenführen, Deduplizieren und das Changelog für neue und verschwundene Codes
- RSS-Feeds und die Zuordnung zu einem Katalogspiel
- Update-Erkennung anhand des `updated`-Zeitstempels und Changelog-Abschnitte
- Live- und bevorstehende Events, ausgeblendete beendete Events
- 30-Tage-Wachstum, kürzere Historie, Fallback auf Gesamtbesuche, `historyDays`
- Entfernen von Snapshots, die älter als 45 Tage sind
- JSON-Schema der Ausgabedateien, inklusive der Abwesenheit von `playing`
- Wiederholung bei HTTP 429 und Abbruch bei einem einzelnen 404
- Trending-Discovery: Deduplizierung, Spam-Filter, nur Spiele mit aktiven Codes, Quellenfehler ohne Abbruch

Die Workflows führen dieselben Tests aus, bevor sie Daten schreiben.

## Social Posts

Drei geplante Workflows stellen Beiträge über die Buffer GraphQL API (`https://api.buffer.com`) in die Free-Queue (höchstens 10 geplante Posts je Kanal). Fehlt `BUFFER_API_KEY_MAIN` oder `BUFFER_API_KEY_IG`, endet der Lauf ohne Fehler. `--dry-run` bzw. das Workflow-Input `dry_run` wählt Spiele aus, postet aber nicht und schreibt den State nicht zurück.

X und Pinterest nehmen bis zu `min(5, freie Slots)` Spiele mit mindestens 3 aktiven Codes und mindestens einem neuen Code gegenüber `data/social-state/x_posted_codes.json`. TikTok und Instagram verlangen zusätzlich 7 Tage Abstand je Spiel. Instagram postet um 10:00 und 20:00 MEZ ein Reel und um 15:00 MEZ einen 4:5 Feed-Post.

Die Social-Skripte brauchen Pillow, ffmpeg und Edge-TTS. Die übrigen Collector bleiben bei der Standardbibliothek.
