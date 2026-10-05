# Plan zur Git Integration im Library Manager

Dieser Plan beschreibt die vorgeschlagene Umsetzung einer optionalen Git Integration. Ziel ist eine zuverlässige Zusammenarbeit an KiCad Libraries mit automatischer Historie, einfacher Bedienung und verständlichen Konfliktentscheidungen. Die Implementierung erfolgt in aufeinander aufbauenden Etappen; automatische Synchronisierung wird erst nach den Tests für Wiederherstellung und Konfliktbehandlung aktiviert.

## Produktentscheidungen

- Libraries bleiben ohne Git vollständig nutzbar. Git wird pro Library ausdrücklich aktiviert; ein vorhandener `.git` Ordner allein aktiviert keine Automatik.
- Eine Git Library verwendet einen konfigurierten Remote und einen bestehenden Arbeitsbranch. Dessen Name wird erkannt und gespeichert; `main` wird nicht vorausgesetzt. Branchverwaltung und Submodules gehören nicht zur normalen Oberfläche.
- Jede abgeschlossene Änderung an einem Part wird als zusammenhängende lokale Änderung gespeichert und bei aktiviertem Git als ein Commit erfasst. Netzwerkzugriff folgt separat.
- Lokale Commits dürfen bei einer normalen Remote Aktualisierung neu aufgesetzt werden. Bereits veröffentlichte Historie wird durch die App nicht umgeschrieben; automatische Force Pushes sind ausgeschlossen.
- Unabhängige Änderungen werden automatisch kombiniert. Widersprüchliche fachliche Änderungen erfordern eine verständliche Entscheidung.
- Das Repository bleibt ein normaler Checkout für Git in der Konsole. Externe Arbeiten pausieren die Automatik, sobald sie erkannt werden.

Ein elektrotechnischer Widerspruch kann nicht zuverlässig durch ein pauschales „lokal gewinnt“ oder „Remote gewinnt“ gelöst werden. Autonomie bedeutet hier: automatisch fortfahren, solange die Bedeutung eindeutig ist, und andernfalls die nötige Entscheidung auf ein Bauteil oder eine Eigenschaft reduzieren.

## Aktueller Stand und Voraussetzungen

Die Library Konfiguration liegt in `src/config.py`, die Registrierung lokaler Ordner in `src/gui/settings_dialog.py`. Die vorhandene Auswahl und die an Worker gebundene Library werden weiterverwendet. Git Funktionen erhalten eine eigene Serviceschicht; Tabs führen keine Git Befehle direkt aus.

Vor der Synchronisierung müssen die Schreiboperationen vereinheitlicht werden:

- `src/part_processor.py` schreibt beim Import Footprint, Symbol und Modell nacheinander. Fehler können bereits geschriebene Teiländerungen hinterlassen. Auch das Ersetzen von Geometrie benötigt eine vollständige Transaktion.
- `src/gui/tabs/edit_tab.py` speichert Symbol und Modelltransformation getrennt. Diese Änderungen müssen gemeinsam erfolgreich sein oder gemeinsam zurückgenommen werden.
- `src/gui/tabs/remove_tab.py` ruft das Löschen der Assets auch bei fehlgeschlagenem Löschen des Symbols auf. Außerdem müssen gemeinsam verwendete Footprints und Modelle erhalten bleiben.
- `src/library_ops.py` verwendet teilweise Regex und einfache Formatprüfungen. Für fachliche Zusammenführungen ist ein Parser nötig, der unbekannte KiCad Felder, Escapes und bestehende Formatierung erhält.
- Offene Formulare benötigen einen Basisstand. Eine Remote Aktualisierung darf keine noch nicht gespeicherten Eingaben überschreiben oder beim späteren Speichern unbemerkt zurücksetzen.

Die benachbarte Library verwendet bereits LFS für STEP, STP, WRL und weitere Dateien. LFS Unterstützung gehört deshalb zur ersten nutzbaren Git Version. In `pyproject.toml` werden bisher nur `icon.ico` und `settings.svg` als Icons für die Installation aufgeführt; die neuen Icons müssen beim Implementieren auch im Wheel und im ausführbaren Bundle enthalten sein.

## Bedienung und Einrichtung

### Libraries hinzufügen

In Settings gibt es zwei gleichwertige Wege: „Lokalen Ordner hinzufügen“ und „Library herunterladen“. Die zweite Option erklärt Git als gemeinsame Änderungsverfolgung und fragt nach Remote URL, Zielordner und Anzeigename.

Der Ablauf zum Herunterladen:

1. HTTPS URLs sowie SSH URLs und die übliche Form `git@host:organisation/repo.git` prüfen. Andere Transportprotokolle werden zunächst nicht angeboten.
2. Git und erforderliche Authentifizierung prüfen; Verbindung mit begrenzter Wartezeit testen. Die Branch Auswahl liegt unter „Erweitert“. Standard ist der vom Remote gemeldete Default Branch.
3. In einen eigenen temporären Nachbarordner klonen. Bestehende Zielordner nicht überschreiben und keine Submodules automatisch initialisieren.
4. LFS Bedarf anhand der Repository Attribute und Pointer erkennen. Falls nötig LFS einrichten und echte Dateien laden. Ein geklontes Repository mit fehlgeschlagenem Checkout gilt nicht als erfolgreich eingerichtete Library.
5. Library Struktur, Dateien, Modellreferenzen und Git Zustand validieren. Abweichende oder mehrdeutige Asset Pfade lassen sich im Einrichtungsdialog zuordnen.
6. Erst bei Erfolg den Zielordner übernehmen und die Library registrieren. Bei Abbruch bleibt die bisherige Konfiguration erhalten. Temporäre Daten können gezielt aufgeräumt oder für einen erneuten Versuch behalten werden.

Ein bestehender lokaler Git Checkout kann ebenfalls registriert werden. Bei mehreren Remotes oder fehlendem Upstream wird die Zuordnung einmal erklärt und gewählt. Ein Ordner ohne Repository bleibt lokal; eine spätere Aktivierung kann ein Repository erzeugen, benötigt aber keinen automatischen ersten Push. Ein Remote Repository auf einem Hosting Dienst wird nicht automatisch angelegt.

### Git und Git LFS fehlen

Die App prüft ausführbare Programme und Fähigkeiten unabhängig voneinander. Ein optionaler Pfad zu Git hilft bei Installationen außerhalb des PATH. Git LFS muss mit diesem Git aufrufbar sein. Mindestversionen werden anhand der tatsächlich verwendeten Funktionen und der Testmatrix festgelegt.

| Zustand | Verhalten und angebotene Hilfe |
| --- | --- |
| Git fehlt | Lokale Libraries funktionieren. Git Einrichtung zeigt „Git installieren“, „Pfad auswählen“ und „Erneut prüfen“. |
| Git LFS fehlt, Library nutzt kein LFS | Git kann normal verwendet werden. |
| Git LFS fehlt, Library nutzt LFS | Synchronisierung und betroffene Schreiboperationen bleiben gesperrt. Hilfe bietet Installation und erneute Prüfung. Lesen vorhandener, echter Dateien bleibt möglich. |
| LFS Objekte fehlen | Betroffene Modelle als nicht verfügbar anzeigen; Pointer niemals als 3D Modell verwenden. Erneutes Laden anbieten. |
| Git nach Einrichtung nicht mehr verfügbar | Git Schreibbetrieb pausieren. Lokal weiterarbeiten erst nach bewusstem Wechsel zum lokalen Modus. |

Git und LFS werden in der ersten Version nicht mit der App gebündelt. Die GUI öffnet bei Bedarf offizielle Installationshinweise; eine automatische Systeminstallation gehört nicht zum Kernablauf. Nur für dieses Repository erforderliche LFS Konfiguration ändern und vorhandene Hooks kompatibel behandeln, statt sie zu überschreiben.

### Identität und Anmeldung

Eine lokale Standardidentität enthält Namen und E Mail. Pro Library kann sie übernommen oder überschrieben werden. Die effektive Identität wird vor der Aktivierung angezeigt und repository lokal als `user.name` und `user.email` eingerichtet. Globale Git Einstellungen bleiben bestehen. Änderungen gelten für zukünftige Commits; alte Autoren werden nicht umgeschrieben.

Identität und Zugang sind getrennt. Für HTTPS nutzt die App vorhandene Credential Helper, für SSH Agent und vorhandene Schlüssel. Tokens, Passwörter und private Schlüssel werden nicht in Library Dateien, Settings oder Logs gespeichert. Authentifizierungsdialoge werden nur bei einer bewussten Aktion geöffnet; Hintergrundprüfungen dürfen nicht unbemerkt auf Konsoleneingaben warten. Git dokumentiert diese Trennung über seine [Credential Helper](https://git-scm.com/docs/gitcredentials).

Unbekannte SSH Hosts benötigen einen sichtbaren, bewussten Vertrauensschritt. Geänderte Hostschlüssel und TLS Fehler werden nicht automatisch umgangen. Namen aus Git Commits sind vom Autor gesetzte Angaben; die Oberfläche behandelt sie nicht als verifizierte Personenidentität.

### Hauptfenster

Neben der Library Auswahl steht ein kompakter Status mit Text und Symbol. Die primäre Aktion heißt „Synchronisieren“. Dazu gibt es eine Änderungshistorie und bei Bedarf „Entscheidung nötig“. Erweiterte Aktionen bieten „Aktualisierungen laden“, „Änderungen veröffentlichen“ und „Automatik pausieren“.

| Anzeige | Bedeutung |
| --- | --- |
| Lokal | Git ist für diese Library deaktiviert. |
| Aktuell | Letzte erfolgreiche Prüfung ergab keine ausstehenden Änderungen; Zeitpunkt anzeigen. |
| 3 Änderungen noch nicht veröffentlicht | Lokale Commits sind vorhanden. |
| Offline, Änderungen lokal gespeichert | Verbindung fehlt; lokale Commit Historie funktioniert. |
| Anmeldung erforderlich | Hintergrundversuche pausieren bis zur Anmeldung. |
| Entscheidung nötig für 2 Bauteile | Eine fachliche Zusammenführung wartet. |
| Externe Änderungen erkannt | Konsolenänderungen oder ein fremder Git Vorgang blockieren die Automatik. |

Status nicht nur durch Farben ausdrücken. Normale Hintergrundfehler aktualisieren den Status, ohne wiederholt modale Dialoge zu öffnen. Alle neuen Texte werden in Englisch, Mandarin, Spanisch und Deutsch unter `resource/localization` ergänzt.

## Architektur und lokale Änderungen

Vorgeschlagene Module unter `src/`:

| Modul | Verantwortung |
| --- | --- |
| `library_transactions.py` | Vorbereitung, Validierung, Dateimanifest, Rollback und Wiederherstellung für alle Schreibwege einschließlich CLI. |
| `git_backend.py` | Aufrufe der installierten Git CLI, Capability Checks, strukturierte Ergebnisse und begrenzte Laufzeiten. |
| `git_service.py` | Repository Prüfung, Identität, gezielte Commits, Historie und veröffentlichte Zustände. |
| `sync_service.py` | Zustandsmaschine, Warteschlange je Repository, Hintergrundprüfung und sichere Integration. |
| `semantic_merge.py` | Verlustfreies Datenmodell, fachlicher Drei Wege Vergleich und Konfliktobjekte. |
| `gui/git_dialogs.py` | Einrichtung, Zugangshilfe, Details und Wiederherstellung. |
| `gui/conflict_dialog.py` | Eigenschaftskarten und synchronisierte Vorschauen. |

Die CLI wird per Argumentliste ohne Shell aufgerufen. Für maschinenlesbare Git Ergebnisse werden geeignete Porcelain Formate und NUL getrennte Pfade verwendet. Fehlercodes, Kontext und strukturierte Ergebnisse bestimmen die Behandlung; lokalisierte stderr Texte allein reichen nicht. Logs werden von Zugangsdaten bereinigt. Netzwerkzugriffe laufen im Worker mit Timeout und Abbruchmöglichkeit. Ein Abbruch eines schreibenden Git Vorgangs muss anschließend seinen Zustand prüfen.

Eine Operation hat eine dauerhafte ID und ein Manifest aus Basisstand, geänderten Pfaden und vorgesehenem Ergebnis. Downloads und teure Vorbereitung erfolgen vor dem kurzen Schreibabschnitt. Vor dem Anwenden wird geprüft, ob sich der Ausgangsstand geändert hat. Pro Repository arbeitet nur ein App Worker gleichzeitig; weitere App Instanzen erkennen dieselbe Sperre.

Der lokale Ablauf ist: Operation vorbereiten, gesamtes Ergebnis validieren, Wiederherstellungsjournal sichern, Dateien übernehmen, genau diese Dateien committen, Ergebnis anzeigen. Bei Git sind ein sauberer Index und keine fremden Änderungen Voraussetzung. Kein pauschales `git add -A`, keine automatischen Stashes fremder Arbeit. Ein erfolgloser Commit führt zu einem dokumentierten Rollback oder einem gesperrten, wiederherstellbaren Zustand; die GUI meldet dann keinen erfolgreichen Abschluss.

Ein Commit entsteht pro abgeschlossener Add, Edit, Remove oder Geometrie Aktion, unabhängig von der Anzahl betroffener Dateien. Eingaben ohne Änderung erzeugen keinen Commit. Commit Betreff und Beschreibung folgen `docs/commit_conventions.md`; eine Operation ID im Trailer erleichtert das Erkennen bereits abgeschlossener Schritte nach einem Absturz. Eine transaktionale Basis funktioniert auch bei deaktiviertem Git.

Dateien sind nicht über mehrere Pfade atomar austauschbar. Das Journal muss deshalb Abstürze zwischen Dateiersetzungen, Indexänderungen und Commit behandeln. Es liegt mit den zugehörigen Sicherungen außerhalb der getrackten Assets. Vor jedem Schreiben gelten Pfadgrenzen, freie Speicherkapazität und unveränderte Basisdaten als Voraussetzungen. Gemeinsame Assets werden anhand tatsächlicher Referenzen gelöscht, statt Dateinamen aus Part Namen abzuleiten.

## Synchronisierung und lineare Historie

Empfohlene Voreinstellung: automatisch prüfen und synchronisieren, sobald Git für die Library aktiviert wurde. Hintergrundprüfungen laufen zum Beispiel alle fünf Minuten, nach lokalen Commits und beim Wiederaufnehmen der App. Das Intervall ist konfigurierbar; parallele oder doppelte Jobs werden zusammengefasst. Bei Verbindungsfehlern wächst die Pause zwischen Versuchen. Die App arbeitet nur während ihrer Laufzeit.

Der Ablauf wird ausdrücklich in einzelne Schritte zerlegt:

1. Repository, aktiven Branch, Upstream, Index, Arbeitsdateien und laufende Git Vorgänge prüfen.
2. Den konfigurierten Remote Branch laden. Ein Fetch verändert zunächst keine Library Dateien.
3. Wenn nur der Remote weiter ist, dessen Stand auf Gültigkeit prüfen und per Fast Forward übernehmen.
4. Wenn nur lokale Commits fehlen, deren Stand prüfen und veröffentlichen.
5. Wenn beide Seiten weiter sind, die bisher unveröffentlichten lokalen Commits auf den neuen Remote Stand aufsetzen. Für jeden Schritt fachlich vergleichen und validieren, auch wenn Git keinen Textkonflikt meldet.
6. Bei echten Konflikten Entscheidungen sammeln. Erst ein vollständig validiertes Ergebnis darf in die aktive Library übernommen werden.
7. Ohne Force an genau den konfigurierten Remote Branch pushen. Bei zwischenzeitlich fortgeschrittenem Remote erneut laden und integrieren; nach beispielsweise drei Versuchen pausieren und verständlich melden.

Das entspricht dem Replay Prinzip von [Git Rebase](https://git-scm.com/docs/git-rebase). Ein normaler [Git Push](https://git-scm.com/docs/git-push) schützt vor dem Überschreiben zwischenzeitlicher Remote Änderungen.

Für die Integration wird ein temporärer, app eigener Checkout mit detached HEAD vorgeschlagen. Die produktive Library bleibt während Konfliktentscheidungen auf ihrem bisherigen gültigen Stand. Dieser Checkout erzeugt keine Benutzerbranches. LFS, bestehende Hooks, Signierung und die Committer Identität müssen auch dort korrekt berücksichtigt werden. Der ursprüngliche Autor bleibt bei wiederaufgesetzten Commits erhalten.

Die Übernahme in die aktive Library benötigt ein eigenes Journal und erneute Prüfung von Branch, HEAD, Index und Dateihashes. Sie erfolgt erst bei geschlossenen beziehungsweise sicher abgeglichenen Bearbeitungsformularen. Git Referenz und Arbeitsdateien sind kein gemeinsam atomarer Zustand; Recovery muss Zwischenzustände erkennen. Bei externer Veränderung wird die Übernahme gestoppt. Eine App Sperre kann unabhängige Konsolenprogramme nicht vollständig ausschließen; die Oberfläche empfiehlt daher, die Automatik für manuelle Arbeiten zu pausieren.

Eine einmal gespeicherte Konfliktentscheidung gilt nur für die dazugehörigen Basis und Versionshashes. Neue Remote Änderungen werden erneut geprüft. Bei einem Push Timeout wird vor dem nächsten Versuch geprüft, ob der Commit bereits auf dem Remote angekommen ist.

Remote Historie, die plötzlich nicht mehr von der zuletzt gesehenen Remote Version abstammt, wird als Sonderfall behandelt. Gleiches gilt für fremde Merge Commits in dem aufzubereitenden lokalen Bereich, unerwartete Branchwechsel oder eine fehlende gemeinsame Basis. Die App pausiert und bietet Diagnose und manuelle Reparatur; sie erzwingt keine neue Historie.

## Fachliche Zusammenführung und Konfliktoberfläche

Der Vergleich verwendet drei Versionen: den gemeinsamen Ausgangsstand, die lokale Änderung und die Remote Änderung. Er arbeitet mit Parts und Eigenschaften, nicht nur mit Textzeilen.

| Fall | Entscheidung |
| --- | --- |
| Nur eine Seite verändert eine Eigenschaft | Änderung automatisch übernehmen. |
| Beide Seiten ändern verschiedene unabhängige Eigenschaften | Beide Änderungen behalten. |
| Beide Seiten setzen denselben Wert | Einmal übernehmen. |
| Gleiche Eigenschaft mit verschiedenen neuen Werten | Benutzer entscheidet. |
| Entfernen gegen Bearbeiten | Benutzer entscheidet über das gesamte Part. |
| Gleichzeitiges Hinzufügen mit derselben Identität | Bei gleichem Inhalt zusammenführen, sonst entscheiden. |
| Gleichzeitiges Hinzufügen verschiedener Parts mit Namenskollision | Umbenennen mit Referenzprüfung oder einen Eintrag auswählen. |
| Unbekanntes Format oder nicht unterstützte Geometrie | Kein automatisches fachliches Merge; komplette Variante auswählen oder manuell bearbeiten. |

Für zuverlässige Zuordnung wird eine dauerhafte Part ID benötigt, die vom bearbeitbaren Namen und der MPN unabhängig ist. Eine verborgene KiCad Symbol Property ist ein möglicher Speicherort und muss auf Formatverträglichkeit geprüft werden. Bestehende Libraries erhalten eine gesonderte, nachvollziehbare Migration. Während der Übergangsphase gilt für unklare Identitäten eine konservative Konfliktentscheidung. Pin und Pad Nummern allein sind keine stabile Identität für Umnummerierungen.

Der Textkonflikt Dialog zeigt eine Karte pro betroffener Eigenschaft. Beispiel für R0603:

| Ausgangswert | Deine Änderung · Julian | Änderung von John Doe |
| --- | --- | --- |
| Widerstand 10 kΩ | Widerstand 22 kΩ | Widerstand 47 kΩ |

Darunter stehen „22 kΩ behalten“, „47 kΩ behalten“, gegebenenfalls „Anderen Wert eingeben“ und „Später entscheiden“. Bereits automatisch kombinierte Eigenschaften bleiben bestehen. Vor Abschluss zeigt die App eine verständliche Ergebnisübersicht und prüft den resultierenden Part.

Bei Symbolen, Footprints und Pin Zuordnungen stehen beide Versionen mit gleicher Zoomstufe nebeneinander. Geänderte Pins, Pads und Flächen werden markiert; Legende und Text erläutern beispielsweise „Pin 3 wurde von GND zu VCC geändert“. Optional lässt sich der Ausgangsstand einblenden. Für ein ganzes Part wird eine zusammenhängende Variante gewählt, wenn unabhängige Einzelentscheidungen seine Konsistenz gefährden.

Pin Mapping, Pad Zuordnung und abhängige Geometrie bilden fachliche Gruppen. Zwei textuell konfliktfreie Änderungen innerhalb einer solchen Gruppe können trotzdem widersprüchlich sein. Die erste Version kombiniert diese Gruppen nur bei eindeutig unabhängigen Änderungen; komplexe parallele Geometrieänderungen erfordern eine Variantenwahl. STEP Modelle werden als vollständige Varianten behandelt, zusammen mit Modellreferenz und abhängigen Transformationen.

Autorennamen werden aus den tatsächlich relevanten Originalcommits und deren fachlichen Änderungen ermittelt. Bei mehreren beteiligten Personen zeigt die Karte mehrere Namen oder „Mehrere Autoren“ mit Details. Commit Datum und Kurz ID stehen unter „Details“. Ein Commit Autor für die gesamte Datei ist keine zuverlässige Feldzuordnung. Auch bei später veränderten fremden Textdateien bleibt die Autoreninformation nachvollziehbar oder wird ausdrücklich als unklar angezeigt.

Die GUI übernimmt ihre Zuordnung aus dem Vergleichsmodell. Git bezeichnet während eines Rebase die Seiten von `ours` und `theirs` aus einer anderen Perspektive; diese Wörter dürfen nicht direkt als „Deine Änderung“ und „Remote Änderung“ übersetzt werden. Siehe die [Rebase Dokumentation](https://git-scm.com/docs/git-rebase).

„Später entscheiden“ speichert den Vorgang dauerhaft und pausiert die Synchronisierung. Die gültige Library bleibt lesbar; Schreiboperationen werden für diese Library bis zum Abschluss oder Abbruch gesperrt. Andere Libraries bleiben nutzbar. „Synchronisierung abbrechen“ verwirft den Integrationsversuch und erhält die ursprünglichen lokalen Commits. Konfliktentscheidungen lassen sich vor dem Abschluss zurücknehmen. Nach einem Neustart lässt sich der Vorgang wieder aufnehmen.

## Dateiformate und Git LFS

Die native Struktur mit einer Symbol Library und einzelnen Footprint Dateien bleibt für die erste Version bestehen. Eine zusätzliche, parallel maßgebliche Datenbank oder generierte Symbol Library würde die Wiederherstellung unnötig erschweren.

Textdateien werden als UTF 8 mit LF gepflegt; Attribute und eine nötige Normalisierung werden als eigene Änderung eingeführt. Der Parser verändert nur betroffene Elemente, erhält Reihenfolge und unbekannte Felder und erzeugt keine neuen UUIDs bei unveränderten Objekten. Abgeleitete Werte wie Suchfelder werden nach einer Zusammenführung deterministisch berechnet, statt als unabhängige Konflikte angeboten zu werden. Tests berücksichtigen die neueren KiCad Felder bestehender Libraries und ältere Importformate.

Nach jeder Integration werden mindestens Syntax, eindeutige Part Identitäten, Symbol Footprint Referenzen, erlaubte Modellpfade und die Konsistenz veränderter Pin Pad Zuordnungen geprüft. Bewusst erlaubte Besonderheiten wie wiederholte Pad Nummern dürfen dabei nicht pauschal als Fehler gelten. Validierung benötigt echte KiCad Beispieldateien; ein Klammerzähler allein reicht nicht.

LFS speichert im Git Verlauf Pointer und die großen Inhalte separat. Die App muss deshalb vor Erfolg prüfen, ob die benötigten echten Objekte verfügbar sind; siehe die [Git LFS Spezifikation](https://github.com/git-lfs/git-lfs/blob/main/docs/spec.md). Ein erfolgreicher normaler Git Fetch allein beweist keine verfügbaren Modelle. LFS Fehler beim Laden und Veröffentlichen erhalten eigene Meldungen; vorhandene Objekte werden offline wiederverwendet.

Ein optionaler semantischer Merge Driver für Konsolen Git kann später auf dem gleichen Vergleichskern aufbauen. Die erste Version hängt nicht davon ab: Auch außerhalb der App erzeugte Commits werden vor einer automatischen Übernahme fachlich geprüft.

## Fehler und Wiederherstellung

Jeder Fehler besitzt einen stabilen Typ, eine kurze Meldung, den Zustand der lokalen Daten und eine passende Folgeaktion. Technische Details sind kopierbar und bereinigt. Automatische Wiederholung ist auf vorübergehende Verbindungsprobleme begrenzt; Einstellungen, Rechteprobleme und Konflikte benötigen gezielte Aktionen.

| Ursache | Reaktion |
| --- | --- |
| Offline, DNS Fehler, Timeout, temporärer Serverfehler | Lokale Commits behalten; mit wachsendem Abstand erneut versuchen. „Änderungen lokal gespeichert“ anzeigen. |
| Anmeldung abgelaufen oder SSH Agent fehlt | Hintergrundzugriff pausieren; Anmeldung beziehungsweise Schlüsselhilfe anbieten. |
| Kein Zugriff oder Repository nicht gefunden | URL und Zugang prüfen lassen. Nicht automatisch ein Ersatzrepository erzeugen. |
| Push wegen fehlender Rechte, Hooks oder Branch Schutz abgelehnt | Lokale Commits behalten; Ursache und Hilfe anzeigen. Bei reinem Lesezugriff Veröffentlichungen deaktivieren. |
| Remote Branch entfernt oder umbenannt | Automatik pausieren und Zuordnung anbieten. Branch nicht stillschweigend neu erzeugen. |
| Detached HEAD oder unerwarteter lokaler Branch | Lesen erlauben, automatische Schreibvorgänge pausieren und Reparatur erklären. |
| Remote Historie ersetzt oder keine gemeinsame Basis | Originalstände sichern und manuelle Klärung anbieten. Kein Force Push. |
| Arbeitsdateien oder Index extern verändert | Automatik pausieren; Ordner und Hinweise zur Konsole anbieten. Keine fremden Änderungen automatisch committen. |
| Fremder Rebase, Merge, Cherry Pick oder Git Sperre | Nicht eingreifen; nach bewusstem Fortsetzen neu prüfen. Lock Dateien nicht blind löschen. |
| Ungültiges Merge Ergebnis oder fehlende LFS Objekte | Aktive gültige Library erhalten; Kandidat nicht veröffentlichen. |
| Commit Hook, Signierung oder LFS Upload fehlgeschlagen | Fehler erklären, lokale Daten sichern und nötige Reparatur anbieten. Vorhandene Vorgaben nicht umgehen. |
| Datei gesperrt, Datenträger voll, Schreibrechte fehlen | Operation nicht als erfolgreich melden; Rollback versuchen, ansonsten Recovery Modus. |
| Absturz während Schreiben, Commit oder Übernahme | Journal und Git Zustand vergleichen; nur nachweislich eigene Änderungen zurücknehmen. Unklarheiten im Recovery Dialog zeigen. |

Git deaktivieren ist jederzeit eine bewusste Option. Vorher werden ausstehende Commits und ein laufender eigener Integrationsversuch erklärt und sicher abgeschlossen oder abgebrochen. Repository und Historie bleiben erhalten. Spätere lokale Änderungen werden beim Reaktivieren zunächst als Änderungen außerhalb der automatischen Historie geprüft.

## Umsetzung in Etappen

| Etappe | Ergebnis | Voraussetzung für den Abschluss |
| --- | --- | --- |
| 1. Sichere Library Operationen | Gemeinsame Transaktionen für Import, Edit, Remove, Pins und Geometrie; Journal; Referenzprüfung; Basisstände für Formulare. | Fehler an jedem Schreibschritt und Neustarts erhalten vollständige, konsistente Daten; bestehende Funktionen ohne Git bleiben nutzbar. |
| 2. Git Grundlage und Einrichtung | Backend, Capability Checks, optionale Git Konfiguration, Identität, vorhandene Checkouts und HTTPS SSH Clone einschließlich LFS. | Kein Git und kein LFS sind verständlich behandelbar; fehlgeschlagene Einrichtung registriert keine halbfertige Library. |
| 3. Lokale Historie | Gezielte automatische Commits, Offline Nutzung, Historienanzeige und Fehler beim Commit. | Genau ein Commit pro erfolgreicher Aktion; keine fremden Dateien und keine No Op Commits. |
| 4. Fachlicher Vergleich | Verlustfreier Parser, Part Zuordnung, Identitätsmigration, Konfliktmodell und Validierung über mehrere Dateien. | Unabhängige Änderungen erhalten beide Absichten; widersprüchliche Werte und fachlich gekoppelte Änderungen werden erkannt. |
| 5. Manuelle Synchronisierung und Konflikt GUI | Isolierte Integration, Fast Forward, Rebase, normaler Push, Autorenkarten und Geometrievorschauen. | Zwei Clients können gleichzeitig arbeiten; Later, Abort, Remote Fortschritt und Neustart verlieren keine lokalen Änderungen. |
| 6. Automatik und Auslieferung | Zeitgesteuerte Prüfungen, begrenzte Wiederholung, Pausen, Wiederherstellung, vier Sprachen und Icon Packaging. | Dauertests, Offline Online Wechsel, Konsolen Git und ausführbare Pakete bestehen die vereinbarte Testmatrix. |

Die Etappen sind abhängig: Hintergrundsynchronisierung wird nicht schon nach dem ersten erfolgreichen Pull aktiviert. Etappe 5 kann zunächst mit manueller Synchronisierung erprobt werden, bevor Etappe 6 die Automatik einschaltet.

## Tests und Abnahme

Integrationstests verwenden temporäre lokale Bare Remotes und mindestens zwei unabhängige Checkouts. LFS Tests ergänzen einen kontrollierten LFS Testserver beziehungsweise reproduzierbare Objekt und Upload Fehler. HTTPS und SSH Einrichtung erhalten außerdem einen eigenen Verbindungstest mit kontrollierter Authentifizierung.

Pflichtfälle sind parallele Bearbeitung verschiedener Parts, verschiedener Eigenschaften desselben Parts, derselben Eigenschaft, Löschen gegen Bearbeiten, Namenskollisionen, gekoppelte Pin Pad Änderungen und Modellkonflikte. Für jeden Fall werden Inhalt, Autorenanzeige und Historie geprüft.

Fehlersimulationen umfassen fehlendes Git und LFS, Timeout, ungültige Zugangsdaten, unbekannte Hosts, Push Ablehnung, Branch Umbenennung, Remote Rewrite, LFS Pointer ohne Objekt, gesperrte Dateien, volle Datenträger sowie Prozessabbruch zwischen Journal, Dateiersetzung, Commit und aktiver Übernahme. Mehrere App Instanzen und externe staged Dateien dürfen keine Vermischung verursachen.

Abnahme bedeutet: Keine als erfolgreich gemeldete Änderung geht bei einem simulierten Fehler verloren; ein abgeschlossener Vorgang enthält gültige zusammengehörige Assets; Fremdänderungen bleiben erhalten; Konfliktentscheidungen benennen Werte und Autoren korrekt; kein automatischer Force Push entsteht; GUI und Bibliotheken ohne Git funktionieren weiterhin. Bundles werden mit und ohne installierte Git Tools auf Windows und den weiteren unterstützten Plattformen geprüft.

## Vorhandene und zusätzliche Icons

`update.svg` passt zu „Synchronisieren“, `pull_changes.svg` zu „Aktualisierungen laden“ und `push_changes.svg` zu „Änderungen veröffentlichen“. `settings.svg` bleibt für die Einrichtung. Der bisherige Refresh einer lokalen Liste und die Remote Synchronisierung müssen durch Text und Tooltip eindeutig unterscheidbar sein.

Für die geplante Oberfläche wären ergänzend diese SVGs hilfreich:

| Vorgeschlagener Dateiname | Bedeutung |
| --- | --- |
| `git_history.svg` | Änderungsverlauf einer Library. |
| `conflict.svg` | Entscheidung bei widersprüchlichen Änderungen. |
| `offline.svg` | Keine Verbindung, lokale Änderungen vorhanden. |
| `pause.svg` | Automatik pausieren oder pausierter Zustand. |
| `resume.svg` | Automatik bewusst fortsetzen. |
| `check.svg` | Erfolgreich geprüft beziehungsweise synchronisiert. |
| `warning.svg` | Fehler oder erforderliche Einrichtung. |

Konflikt, Pause und Warnung haben die höchste Priorität; die übrigen Funktionen können zunächst mit beschrifteten Buttons oder Standardsymbolen arbeiten. Icons sollen in beiden Themes lesbar sein und durch Text sowie Tooltips ergänzt werden. Die konkreten Symbole werden vor der Integration visuell geprüft.
