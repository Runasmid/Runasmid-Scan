# RÚNASMID Scan 2.0 — Beta 10

**Born from practice. Forged for practice.**  
**Aus der Praxis entstanden. Für die Praxis geschmiedet.**

## English

RÚNASMID Scan is an open-source scanner plug-in for native GIMP 3 installations on Linux, using SANE. The software is free; optional support is not required for any function.

- Flatbed preview, precise selection and automatic content selection.
- Device-specific scan settings and calibration.
- Image adjustments and document-feeder batch scanning (where supported by the scanner).
- German and English interface, help and manuals.

### Install / update

1. Extract the entire release ZIP into its own folder.
2. Close GIMP and open a terminal in the extracted folder.
3. Run `bash start.sh`.
4. Select **Install** or **Update** in Heimdall. Follow its system check and confirm the destination.
5. Start GIMP and choose **File → Scan …**.

Heimdall also supports uninstalling, restoring a local backup and repairing an interrupted installation. Updates retain the existing device-specific settings. Do not run the installer as root.

### Requirements and beta status

Native GIMP 3 with matching GI libraries, Python 3, GTK 3, SANE and a working scanner driver. Tested on Zorin OS 18 Pro, GIMP 3.2.2 and Brother MFC-L3710CW with SANE-AirScan. Other versions, distributions and scanners have not yet been verified; Flatpak has not been tested.

See the English PDF under `docs/`. Please report the scanner model, Linux and GIMP versions, error message and reproducible steps to development@runasmid.de. Avoid including private documents or unrelated personal information in reports.

## Deutsch

RÚNASMID Scan ist ein Open-Source-Scanner-Plug-in für native GIMP-3-Installationen unter Linux auf Basis von SANE. Die Software ist kostenlos; alle Funktionen sind unabhängig von freiwilliger Unterstützung verfügbar.

- Flachbett-Vorschau, präziser Auswahlrahmen und automatische Inhaltsauswahl.
- Gerätespezifische Scanparameter und Kalibrierung.
- Bildkorrekturen und Stapelscans per Dokumenteneinzug, sofern vom Scanner unterstützt.
- Deutsche und englische Oberfläche, Hilfe und Handbücher.

### Installieren / aktualisieren

1. Das vollständige ZIP in einen eigenen Ordner entpacken.
2. GIMP schließen und im entpackten Ordner ein Terminal öffnen.
3. `bash start.sh` ausführen.
4. Im Heimdall-Installer **Installieren** oder **Aktualisieren** wählen, die Systemprüfung abwarten und das Ziel bestätigen.
5. GIMP starten und **Datei → Scannen …** wählen.

Heimdall unterstützt auch die Deinstallation, die Wiederherstellung lokaler Sicherungen und die Reparatur einer unterbrochenen Installation. Beim Aktualisieren bleiben die gerätebezogenen Einstellungen erhalten. Den Installer nicht als root ausführen.

### Voraussetzungen und Beta-Status

Native GIMP-3-Installation mit passenden GI-Bibliotheken, Python 3, GTK 3, SANE und funktionierendem Scannertreiber. Getestet unter Zorin OS 18 Pro, GIMP 3.2.2 und Brother MFC-L3710CW mit SANE-AirScan. Andere Versionen, Distributionen und Scanner sind noch nicht verifiziert; Flatpak ist nicht getestet.

Das deutsche PDF findest du im Ordner `docs/`. Fehlerberichte bitte mit Scannermodell, Linux-/GIMP-Version, Fehlermeldung und nachvollziehbaren Schritten an development@runasmid.de senden. Keine privaten Scanvorlagen oder unnötigen persönlichen Daten mitsenden.

## Source, licenses and support / Quellcode, Lizenzen und Unterstützung

- Python source code, translation sources and installer scripts are included in this archive. The plug-in payload is `Runasmid-Scan-2.0.zip`.
- Programmquellcode, Übersetzungsquellen und Installer-Skripte sind vollständig als Dateien enthalten. Das Plug-in liegt im inneren ZIP `Runasmid-Scan-2.0.zip`.
- Software: GPL-3.0-or-later — `COPYING`.
- Documentation / Dokumentation: CC BY-SA 4.0 — `LICENSE-DOCS.md`; PDF and editable ODT under `docs/` in the release archive.
- Branding / Markengrafiken: `BRANDING.md`; third-party components / Fremdkomponenten: `THIRD-PARTY.md`; `AUTHORS.md`, `CREDITS.md`.
- Optional / freiwillig: **Support the Forge** — https://ko-fi.com/runasmid. The button below Help and controls opens this page only when clicked. / Der Button unter Hilfe und Bedienung öffnet die Seite erst beim Anklicken.

The language normally follows the system environment. For testing, completely close GIMP and start `RUNASMID_LANG=en gimp` or `RUNASMID_LANG=de gimp`.
Die Sprache folgt normalerweise der Systemumgebung. Zum Testen GIMP vollständig schließen und mit `RUNASMID_LANG=en gimp` oder `RUNASMID_LANG=de gimp` starten.
