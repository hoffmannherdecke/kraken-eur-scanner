# R7-Strategiewirkung

Dieser Entwicklungsstand ergänzt den nativen Sweep um einen optionalen Empfänger für akzeptierte Entscheidungsquotes. Meldungen werden nach der Schutzentscheidung übergeben. Schreib- oder Formatfehler des lokalen Empfängers unterbrechen den bereits abgeschlossenen Sweep nicht.

Der bestehende Follow-up-Aufrufer kann den nativen Sweep mit `observed_sweep(native, observation_dir, **kwargs)` aus `R7-Paper-Nachbetrachtung.py` ausführen. Die bestehende Nachbetrachtung ruft außerhalb der Schutzentscheidung nach dem Journal-/ACK-Abgleich einmal je Auswertungsfenster `evaluate_native_aftercare(native, trial, runtime_identity, journal, ack_file, observation_dir, snapshot_dir, output, horizon_minutes)` auf. Dieser Einstieg liest Journal, ACK und native Minuten-Snapshots direkt. Er verwendet den vorhandenen Replay und Lernvergleich. Identische Eingänge ergeben denselben Berichtspfad. Ein vorhandener Altexport kann über den bisherigen CLI-Einstieg weiter ausgewertet werden.

Der R7-Fachowner bindet diese beiden Einstiegspunkte im Originalhost-Treiber und der bestehenden Nachbetrachtung ein. Für den bereitgestellten Release-Commit sind `source_commit` und `native_position_module_git_blob` der Trial-Version auf dessen geprüfte Werte zu setzen. Die P1/P2-Parameterfelder selbst bleiben gleich. Reine Änderungen an den Testwerten erfolgen anschließend in der Trial-JSON. Bei einer tatsächlichen Strategieänderung liefert der Strategieprozess einen vollständigen, kopierbaren PowerShell-Auftrag. Der Aufruf `& $operator -Mode Parameters -ParameterContractJson $vertrag` steht im selben Block wie die vollständige fachliche JSON-Zuweisung zu `$vertrag` (ein einfach quotierter PowerShell-Here-String). Der Auftrag muss direkt auf den installierten Operator verweisen und alle effektiven Werte für Budget, Gültigkeitsbeginn, Bestandspositionsbehandlung, Ausstieg und Stage2 enthalten. Keine Platzhalter, separate Vertragsdatei oder Verweise auf Testprofile. Serien- und Strategiebinding ergänzt der Operator aus der installierten Runtime. Andere Betriebsmodi erhalten keinen Vertrag. Der vorhandene Notebook-Modus signiert den technisch gebundenen Parametersatz. Der laufende Writer übernimmt ihn über seinen geschützten Versionskanal. `parameter_check` prüft die Struktur und Profilgleichheit eines vorliegenden Ausführungsvertrags ohne Signatur- oder Aktivierungsschritt.

Gezielte Prüfung ab Repository-Wurzel:

```powershell
python -B tools/r7_strategy/R7-Paper-Nachbetrachtung-Test.py .
```
