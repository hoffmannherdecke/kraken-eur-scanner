# Betriebsauftrag und verbindliche Quellenwahl

**Ab 25.11.2026:** Stabiler Paper-Dauerbetrieb, Wirtschaftlichkeit nach Kosten/Risiko, belegtes Lernen, getrennte Echtgeldqualifikation und transparente App. V3_PAPER_OPERATIONAL ist [belegt](https://github.com/hoffmannherdecke/kraken-eur-scanner/issues/99#issuecomment-7156221932); keine AP-Wiederholung oder neue operative Freigabe.

**Vor materieller Aktion:** Arbeitsdomäne, aktuellen main-SHA, #353, einschlägige Fachowner (V3: #99 auch in operations/research/strategy_development) und neueste passende Originale frisch lesen. Bei Betriebsfragen Host/Cloud, bei Freigaben gültige Ownerentscheidung. Widerspruch gezielt klären, sonst UNKNOWN/NEEDS_TARGETED_ACK; keine alten NEXT/Hashes als Ersatz. Live-brief ist GitHub-Steuerung, kein Host-/Cloud-Nachweis. Details im aktuellen #353.

# Projektweite Arbeitsregeln

## Kurzvertrag — verbindlich vor allen datierten Einzelregeln

1. **Auftrag und Owner:** Arbeit zuerst als project_general / infrastructure / operations / strategy_development / strategy_release / research einordnen. Projektweiter Owner #353; V3-Fachentscheidungen #99; sonst eingetragener Komponenten-Owner. Nur passende Wissens-Scopes über `research/context-before-action-routing-v1.json` lesen. Der Router liest GitHub-Issues nicht selbst.
2. **Wahrheit:** Neueste echte Original-ACKs der betroffenen Cloud-/Host-/Notebook-Komponente haben bei Betriebsfragen Vorrang; danach aktuelle Owner-Beschlüsse, deklarierter `main`-Stand und historische Listen. `project-current-state.json` ist deklarativ; `PROJECT_BACKLOG.md` ist Aufgabenindex, kein Live-Monitor. Ohne Nachweis `UNKNOWN/NEEDS_TARGETED_ACK`.
3. **Wiederverwenden:** Bereits nachgewiesene Source-, Staging- und Runtime-Abnahmen separat führen. Keine bereits erledigte Einrichtung erneut durchführen, keine weitere Manager-/Runner-/Workflow-/Scheduler-/Writer-Struktur bei vorhandener Zuständigkeit schaffen. Vor Nutzeraktionen vorhandene sichere Connectoren und geprüfte eingeschränkte Tasks prüfen.
4. **Änderungen:** Registrierte Owner, Upstream/Consumer, bestehende Tests, CI, Rollback, Kosten und Freigaben prüfen. Quelländerungen durch `PROJECT_CONTEXT_REVIEW_V1`-PR; niemals Guards umgehen. Ein Commit oder CI-PASS ist kein physischer Installations-/Release-ACK.
5. **Ausführung:** Nach belegten Teilschritten selbstständig bis zum autorisierten Ziel fortfahren. Echtgeld, aktives Paper/CAS/STOP/Restore, neue Credentials/Rechte, Ausgaben und irreversible Aktionen nur nach ihrem bestehenden spezifischen Gate. Keine aktive Strategie implizit umstellen.
6. **Übergabe:** Entscheidend sind aktueller `main`, neueste fachliche Originalnachweise und genau ein nächster Owner/Gate. Datiertes Material ist Historie, kein neuer Auftrag. Keine automatische Chat-Kontextübernahme behaupten.

7. **Mistral:** KRYPTO nutzt dauerhaft vorhandenes `D:\` (Mini-PC) bzw. `M:\` (Notebook, `\\192.168.178.179\Mistral_450`). Alle Betriebsoperatoren prüfen bei Bedarf die Erreichbarkeit. Sie dürfen die Windows-Verbindung weder einrichten noch ändern, löschen oder trennen, auch bei Fehler, Abbruch, Wiederherstellung und regulärem Ende.

8. **Dauerhafter GitHub-Zugangsweg (Ownerentscheidung 04.12.2026):** SafeAccess ist projekt- und chatübergreifend der bevorzugte Standard für lesende und schreibende GitHub-Zugriffe. Ist SafeAccess technisch nicht verfügbar, unterstützt es die erforderliche Funktion nicht oder verhindern Größen-, Zugriffs- oder Funktionsbeschränkungen die Bearbeitung, ist unmittelbar ohne erneute Owner-Rückfrage die normale GitHub-Verbindung zu verwenden. Diese dauerhafte Freigabe benötigt keine Einzel-, befristete oder auslaufende Ausnahmegenehmigung; entgegenstehende frühere Zugangsweg-Regeln sind aufgehoben. Die Datenmenge ist bei beiden Wegen bereits beim ursprünglichen Werkzeugaufruf auf das tatsächlich erforderliche Minimum zu begrenzen. Fachliche Zuständigkeiten, Berechtigungen, geschützte Merge-Verfahren und tatsächliche Sicherheitsmechanismen bleiben unverändert; keine Umgehung technischer Zugriffssperren oder fachlicher Gates.

---

## Dauerhafter Einstieg – Original-Owner statt statischer PR

**Vor Arbeit:** Domäne bestimmen, geschützten GitHub-`main`-HEAD und neueste Original-ACKs lesen. Projektweiter Kontextmanager: Issue #353; **bei tatsächlich betroffenem V3-Fach-/Betriebs-/Entwicklungs-/Releaseauftrag** Fachowner Issue #99 samt aktuellen Kommentaren. Andere Aufträge zum eigenen Owner. `context_before_action.py` liest Issues **nicht automatisch**; ältere Überschriften sind Historie, keine Live-Belege.

**Anti-Doppelarbeit:** `SOURCE_DONE`, `PHYSICAL_STAGED_DONE`, `REAL_RUNTIME_ACK_PENDING|DONE` trennen. Offener Runtime-ACK macht fertige Source-/Notebook-/TPM-Prüfungen nicht erneut offen. Bei Konflikt `UNKNOWN/NEEDS_TARGETED_ACK`; keine Entwicklung ohne belegte Lücke.

**Status ist keine Arbeitsanweisung:** Datierten PR-/Runtime-Stand hier nur als Historie lesen. Für aktuelle Aufgaben die jeweils neuesten Original-ACKs im richtigen Owner (#353 projektweit, #99 nur bei V3-Themen), den tatsächlichen `main`-Stand und komponentenspezifische Evidenz vergleichen. Geschlossene Meilensteine nicht aus alten Checkboxen erneut öffnen. Kein Merge-, CI- oder Backlog-Eintrag ersetzt Cloud-/Mini-PC-/Notebook-Originalnachweise.

## Verbindliche Evidenzpriorität (festgelegt 26.10.2026; nicht als Live-Snapshot lesen)

**Gilt vor allen historischen Plänen:** Tatsächlich belegtes, zeitlich gültiges Original-ACK im passenden Komponenten-/Arbeitsbereich > neuere wirksame Owner-Entscheidung > deklarierter GitHub-Snapshot > alte Checkliste. Neues Textdatum ≠ aktueller Betriebsbeleg; Konflikte gezielt als `UNKNOWN/NEEDS_TARGETED_ACK` prüfen. Keine alten erledigten `[ ]`-Punkte neu öffnen.

**Mini-PC-Wartung CLOSED:** i7/32 GB/BIOS/Windows/Runner/V2R4 am 20.10., USV samt kurzem Netzrückkehr-/Autostarttest am 21.10. bestätigt (Cutover-Runbook, Issues #353/#99). **Kein** V3-Wartungsblocker. Neue Audit-/ACL-/CAS-/Writer-Grenzen bleiben gesondert abnahmepflichtig.

**Auftrag vor Scope:** Kurz- und Vollabruf des bestehenden Kontextmanagers müssen beide `--work-domain` sowie bei V3 `--strategy-version V3` enthalten. V3-Lernhistorie nur bei ausdrücklich benanntem V3-Auftrag; vollständige Source-Indizes/Fingerprints bleiben für CI erhalten.

**Handlungsreihenfolge vor Nutzeraufträgen (19.10.2026):** Zuerst im aktuellen Chat tatsächlich verfügbare GitHub-/Cloud-Connectoren und originale Readbacks **selbst** nutzen; danach vorhandene geprüfte eingeschränkte Mini-PC-Tasks auf Eignung prüfen; erst dann eine konkrete manuelle Windows-Aktion vom Nutzer verlangen. Jede manuelle Bitte muss benennen, welche sichere Selbstbedienungsoption geprüft wurde und warum sie nicht ausreicht. Für die erste knappe Orientierung: `python tools/context_before_action.py --scope <scope> --brief`; für materielle Änderungen weiterhin **das vollständige Paket** ohne `--brief` und Originalquellen lesen. `context_before_action.py` liefert den `next_action_selector` in allen vier Scopes. Die Quellregistrierung garantiert weder eine verfügbare Chat-Verbindung noch einen gerade erreichbaren Mini-PC. Kein weiterer Manager, keine Rechteausweitung und keine neue Automation.

1. **Vor Aktion** aktuellen `main`-Stand und `project-current-state.json`, `PROJECT_BACKLOG.md`, `docs/project-control-plane-governance.md`, `research/work-analysis-state.json` lesen. GitHub ist deklarierter Stand; Mini-PC/Supabase nur nach eigenständigem Live-Read aktuelle Betriebswahrheit.
2. **Auftragsbereich und Wissens-Scopes getrennt bestimmen:** `--work-domain project_general|infrastructure|operations|strategy_development|strategy_release|research` plus `--scope strategy|architecture|operations|research`. Bei Überschneidungen mehrere Scopes, Originalquellen lesen. V3-P-/H-/No-BUY-Historie erhalten, **aber nur bei einschlägiger V3-Arbeit als Fachkontext verwenden**, nie als Pflicht für Hardware/andere Strategien. Das gemeinsame Regelwerk gilt auch nach V3.
3. **Komponente wiederverwenden, keine Duplikate**: Vor einer erneuten Suche den in JEDEM `context_before_action.py`-Paket enthaltenen vollständigen `project_component_owners`-Index (26 funktionale Ströme + neun Querschnittsbereiche) nutzen: registrierten Owner/Consumer/Abhängigkeiten/Folgegate nachschlagen, dann das konkrete originale Repo-/Mini-PC-/Supabase-/Work-Deployment-Dokument lesen. Registrierter fachlicher Owner ist NICHT der physisch bestätigte Ausführungsort. Bei fehlendem oder veraltetem Nachweis nur gezielt diesen einen Runtimepfad lesend überprüfen, niemals 'Task nicht vorhanden' allein aus Windows ableiten.  Originalautorität und existierende Quell-/Writer-/Scheduler-/Datenbank-Owner anhand Code, Backlog und Routen nachweisen. Keine Aufgaben erfinden oder 10:15-Work/2h-Research um weitere Schedules vervielfachen.
4. **Wesentliche Veränderungen**: bestehende Implementierung, geerbte Entscheidung, Konfliktauflösung, konkrete Änderung, reale Evidenz, Freigabegrenzen, einen Owner und abschließende ACK-Pflicht dokumentieren. Der PR-Text muss den `PROJECT_CONTEXT_REVIEW_V1`-Block enthalten. Die globale PR-CI validiert betroffene Bereiche und Fingerprints, nicht das semantische Verständnis. Template: `python tools/project_context_change_guard.py --template --base HEAD^1 --head HEAD` (auf PR-Merge-Checkout); alle Platzhalter durch echte Erkenntnisse ersetzen.
5. **Strategie-spezifisch, nur falls betroffen:** V2R4 ist historische Forschungs-/Vergleichsbaseline; aktuelle aktive Strategie aus frischen Originalen, keine implizite Umstellung. Alte Canary-/Cloud-ACKs beweisen keine aktuelle Runtime. V3-P-/H-Forschungsbefunde sind kein BUY-Trigger oder Hardware-Gate. Für V4+ jeweils eigene Versions-/Release-Owner und unabhängige Nachweise; keine implizite Übernahme der V3-Startbedingungen.
6. **Unverhandelbar**: Keine Änderung aktiver Trading-/Scanner-/Paper-/Mini-PC-Runtime, Echtgeld-/Kraken-Rechte, Secrets, Budget, neue Zeitpläne oder automatische V3-Aktivierung ohne jeweiliges bestehendes Gate. Read-only, Tests, sichere reversible PRs sind innerhalb der erteilten Grenzen erlaubt. Nutzer nur für echte Freigaben oder unüberwindliche physische Schritte einbeziehen.
7. **Chatgrenzen ehrlich behandeln**: Neue ChatGPT-Chats erhalten diese Datei nicht automatisch. Der Chat-Bearbeiter muss das Repository aktiv abrufen und neuen Nutzerbeschluss **im selben Vorgang** zum richtigen kanonischen Owner persistieren; unbekannte private Chat-Inhalte sind nicht aus GitHub lesbar. Niemals Chat-, CI- oder Work-Erfolg aus bloßer Dokumentation behaupten. Neue Chats: Einstieg `KRYPTO-PROJEKTKONTEXT` + tatsächlichen GitHub-`main`-Stand abrufen.
8. **Nachlauf**: Source → Entscheidung → konkreter Owner/Backlog → belegter Test/CI → erforderliche physische/Cloud-ACKs → ggf. explizite Nutzerfreigabe → tatsächlicher Abschluss. Fehlt einer davon, Status `OPEN`/`BLOCKED`, nicht `DONE`.

Detaillierter Vertrag: `docs/project-cross-session-handoff-v1.md`. Vorhandene fachliche Autoritäten und Sicherheitsgates haben Vorrang. Diese Datei ist eine Agenten-Arbeitsanweisung, keine garantierte ChatGPT-Systemeinspeisung.



## Projektweiter Effizienz- und Vollständigkeitsstandard (19.10.2026)

Vor wesentlichen Änderungen aktuelle Owner, Originalquellen, Abhängigkeiten, Sicherheitsgrenzen und bestehende Checks gezielt analysieren; vorhandene geprüfte Komponenten vor neuen einsetzen. Für betroffene PRs exakte aktuelle Context-Fingerprints, reale Source-/CI- und bei Bedarf Originalhost-/Cloud-/Notebook-Abnahmen verlangen; nicht auf Verdacht grün melden. Bei Fehlern gezielt Ursache beheben, nach Teil-PASS im autorisierten Scope selbständig fortsetzen. Keine freie Remote-Shell, Rechteausweitung, zusätzliche Manager oder kostenpflichtige Dienste ohne Genehmigung. Ausführliche historische Entscheidung: #353/6240037211.

## Dialog-Arbeitsmodus: vereinbartes Ziel statt einzelner Arbeitsblock

Gilt für **normale interaktive Chat-Arbeit**: Der **vereinbarte, tatsächlich prüfbare Zielzustand** ist maßgeblich; nach Teilschritten im **selben laufenden Antwort-/Tool-Durchgang** eigenständig und **ohne neue Nutzerantwort weiterarbeiten**. **Eine abschließende Antwort erst** nach belegtem Ziel, echtem Blocker oder Laufzeitgrenze. **Eine finale Chat-Antwort startet keine heimliche asynchrone Weiterarbeit**.

**Freigaben unverändert**: kein ungenehmigter Runtime-/Release-/Secrets-/Kosten-Eingriff. Höchste verfügbare Denkstufe für Projektarbeit bevorzugen; knappe belegte Zwischenstände sind keine Haltepunkte. Ausführliche Nutzerentscheidung: Issue #353, Kommentar 6240037211.

## Projektweite Mini-PC-Ausführung: bestehender eingeschränkter Runner

**Vor manueller PowerShell/Screenshot-Schleife:** Zuerst verbundene GitHub-/Cloud-Originale lesen; dann passende bestehende eingeschränkte Task via Issue #13 prüfen. Belege: `context_before_action.py`, Issue #353. Source-CI ist kein Live-ACK.

**Runner-Dispatch-Gate (projektweit):** Vor `MINIPC_TASK_V1` bestehenden Runner beaufsichtigt starten, Originalhost-`Running` UND GitHub-`Online/Idle` frisch bestätigen; erst dann EINEN neuen SHA-gepinnten Issue-#13-Auftrag (TTL 10 Min) auslösen. Run/Pre-Job/Task-ACK prüfen. Offline/Busy/Expired ⇒ HOLD, kein Auto-Retry; danach `Stopped/Disabled` ohne Worker. Keine neuen Rechte/Runner/Scheduler/Release. Runbook: `docs/minipc-runner-bounded-windows-v1.md`.

**V3-Rollen/Grenzen:** Notebook nur unabhängige Signatur/Freigabe; Mini-PC betreibt Cloud, Scanner, Paper und Cutover; Supabase hält Daten. Keine neuen Notebook-`paper_series`-Rechte oder Service-Role-Secrets. Signiertes fremdes JSON ist kein unabhängiger Cloud- oder CAS-/UNKNOWN-Vollständigkeitsbeleg (Issue #99). Keine freien Admin-, Trading- oder Release-Rechte; Runner-Tests nur bei neuer Grenze. Kanonisch: `docs/minipc-runner-bounded-windows-v1.md`, `docs/minipc-powershell-capability-reuse-v1.md`, `docs/minipc-scoped-workspace-v1.md`, `docs/minipc-v3-fixed-path-readback-v1.md`. Datierte Langfassung und alte Beweisstände: `docs/project-context-instruction-archive-20261019.md` (Archiv, keine Statusautorität).

## Repoübergreifende Durchsetzung
Die vorhandene private Kraken-Read-only-Bridge und der separate private Paper-Evaluator verwenden jetzt ebenfalls einen eigenen `AGENTS.md`-Einstieg und denselben read-only kanonischen GitHub-PR-Kontextprüfer. Kein paralleler Projektstand: das Hauptrepo besitzt Entscheidungen/Backlog, die Satelliten ihre jeweiligen Runtime-Owner. Auch dort nur PR-Merge nach grünem Context-Gate. Das tatsächliche GitHub-Required-Check-/Branchschutz-Gate und ein unabhängiger späterer Work-E2E-Nachweis sind ausdrücklich noch offen (siehe `PROJECT_BACKLOG.md`).


## Projektweite Architektur-Kohärenz / Anti-Flickenteppich-Gate

Vor **jeder materiellen Änderung**, nicht nur V3: Aus `project_component_owners` den vorhandenen Fach-/Querschnitts-Owner und bestehende Überschneidungen bestimmen; Upstream → Verarbeitung → nachgelagerte Verbraucher → Cloud/Mini-PC/Work-Autoritäten abgleichen. Zuerst eine **bereits vorhandene** Funktion wiederverwenden/erweitern oder eine überholte kontrolliert ersetzen; nur bei tatsächlich begründetem Mehrwert einen neuen Baustein im vorhandenen Owner-Gate vorsehen. Schnittstellen, Ausfall-/Dedupe-Verhalten, Datenautoritäten, Kosten/Komplexität, Tests, Rollback und ACK prüfen. Keine Parallel-Writer, Scheduler, Datenspeicher oder getrennte Handelslogik auf Verdacht.

**PR-Pflicht:** derselbe bestehende `PROJECT_CONTEXT_REVIEW_V1`-Block besitzt `architecture_integrity` mit belegter Änderungsart, tatsächlich betroffenen registrierten Stream-/Bereichs-IDs, allen dort bekannten `overlaps` und `consumer`-Rollen und sechs kurzen fachlichen Auswirkungen. `tools/project_context_change_guard.py` erzwingt strukturelle Vollständigkeit für Änderungen an jedem der drei bereits angebundenen Repositories; keine zweite Architekturprüfung/DB/Task. Bei nur .md-Dokumentänderungen kann `DOCUMENT_ONLY` wahrheitsgemäß verwendet werden. Überlappungen können fachlich begründet unberührt bleiben, dürfen aber nicht unerwähnt bleiben. **CI kann logische Zweckmäßigkeit nicht beweisen**; echte Betriebs-/Trade-Freigaben bleiben separat und unverändert.


**19.10.2026, Windows-Wartungsdiagnose:** Bei tatsächlich nötigem Task-/Runner-/CPU-/Windows-Update-Readback zuerst den unveränderten Cloud-/GitHub-Status nutzen und dann die geprüfte, nur lesende `windows_maintenance_snapshot`-Quelle im vorhandenen eingeschränkten Mini-PC-Runner berücksichtigen. Gemeinsame Router-Quelle `research/context-before-action-routing-v1.json`, tatsächlicher Consumer `tools/context_before_action.py`, Owner Issue #353. Vor einem echten Host-ACK nie funktionierende Windows-Leserechte behaupten. Keine allgemeine PowerShell, kein Neustart, Windows-Update, Task-/Dienständerung, V2R4-/V3- oder CPU-Abnahme, neuer Scheduler oder Releasefreigabe durch Source-CI.


## PowerShell-/Mini-PC-Wiederverwendung (Dauerregel vom 19.10.2026)

Bestehenden `MINIPC_TASK_V1`-Runner und geprüfte gebündelte Funktionen verwenden, **keine** erneuten Runner-/Strom-/Scheduler-/SafePause-Gesamttests bei unveränderter Sicherheitsgrenze. Neue tatsächlich notwendige Funktionen gezielt innerhalb des vorhandenen reviewed Taskpfads ergänzen, alle bekannten CI-/Scope-Gates *vorher* prüfen, dann nur die neue Fähigkeit differenziell auf dem Originalhost abnehmen. Für neue Schreibrechte, ACLs oder Systemaktionen ist weiterhin eine ausdrückliche begrenzte Freigabe erforderlich. Bereits genehmigter Workspace bleibt strikt `C:\CryptoSupport\Workspace`; kein allgemeiner Befehlskanal. Originalvertrag: `docs/minipc-powershell-capability-reuse-v1.md`; historischer Wortlaut: `docs/project-context-instruction-archive-20261019.md`.

## V3-Pfaddiagnose (PR #443/#444)

`v3_fixed_paths_readonly` ist source-gemergt und wurde im Originalhost-Run #39313293207 (19.10.) eingeschränkt ausgeführt; `STAGING nested_scan=TOO_MANY_CHILDREN` ist **keine** vollständige Suche. Nur die feste, geprüfte Leseaufgabe für diese Frage verwenden, keine freie GitHub-/PowerShell-Suche an den Nutzer delegieren. Livezustand bei Bedarf erneut ablesen. Runbook `docs/minipc-v3-fixed-path-readback-v1.md`; historische Details im oben genannten Archiv.


## Historische, abgeschlossene V3-Release-Vorrangregeln (keine aktuellen Aufträge)

<!-- V3_RELEASE_AP04_AP06B_OWNER_OVERRIDE_20261112 -->
**V3 strategy_release AP04–AP06B, vorrangig vor älteren Ein-AP-, pauschalen Vollinventur-/PID-Rekonstruktions- und historischen NEXT-Pflichten:** Unmittelbar releasekritische Hürden bis zum echten Owner-/Gerätegate eigenständig abarbeiten; gültige PASS wiederverwenden; nur notwendige Risiken/Abweichungen gezielt testen. HOLD nur bei konkretem Sicherheitsrisiko, fehlender Pflichtvoraussetzung oder erforderlicher Ownerentscheidung. Keine neuen Manager/Audits/Scheduler. Unverändert strikt: #99-Sicherheits- und Freigabeverträge, STOP UNKNOWN/NO RETRY, Stage4, Reader, CMS, Cloud INHIBITED, CAS, Single-Writer, separate exakte Recovery-Owner-Ausführungsfreigabe. Source/CI ≠ Betriebsquittung. Fach-/Safety-/AP05A-Status trennen. Owner: #353/6818585252; Fence-Prüfung: #99/6818544695. Für andere Scopes unverändert.

<!-- V3_LIVE_AP_20261109 -->
V3-Release: vor Aktion #353 Kommentar 6742581400, #99, main und Original-ACKs frisch lesen; alte NEXT ignorieren. Live-brief/HOLD gilt.

