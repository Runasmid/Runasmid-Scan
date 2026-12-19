# RÚNASMID Scan 2.0

<!-- installer-download -->

## Download / Installation

**[⬇ Download RÚNASMID Scan 2.0 – Beta 10 (Installer ZIP)](https://github.com/Runasmid/Runasmid-Scan/releases/download/v2.0-beta.10/Runasmid-Scan-2.0-Beta-10.zip)**

[SHA-256 Checksum / Prüfsumme](https://github.com/Runasmid/Runasmid-Scan/releases/download/v2.0-beta.10/Runasmid-Scan-2.0-Beta-10.zip.sha256) · [Release Notes](https://github.com/Runasmid/Runasmid-Scan/releases/tag/v2.0-beta.10)

**EN:** Download the installer ZIP above, not the source
code archive from the green Code button.

**DE:** Das Installationspaket bitte über den obigen Link
herunterladen, nicht über den grünen Code-Button.

---



**Born from practice. Forged for practice.**  
**Aus der Praxis entstanden. Für die Praxis geschmiedet.**

<img src="plugin/runasmid-dev/brand-light.png" alt="RÚNASMID Scan – Gungnir" width="160" align="right">

## English

RÚNASMID Scan is a free, open-source scanner plug-in for native GIMP 3 installations on Linux, using SANE. Scan documents and pictures directly into GIMP without switching to another application.

- Flatbed preview and precise or automatic content selection
- Brightness, contrast, gamma, black/white points and B&W threshold
- Device-specific scan settings and calibration
- Document feeder batch scanning where supported by the device
- German and English interface, help and manuals
- Heimdall Installer with update, backup, restore and package integrity checks

### Download and install

Open the **Releases** section of this repository and download the installer ZIP named `Runasmid-Scan-2.0-Beta-10.zip` (not the automatically generated source archive). An optional SHA-256 checksum file is provided alongside it.

Extract the entire ZIP into its own folder, close GIMP, open a terminal in the extracted folder and run:

```bash
bash start.sh
```

Select Install or Update, then start GIMP and use **File → Scan …**.

[English user manual (PDF)](docs/Runasmid-Handbuch-EN-2.0.pdf) · [Editable ODT](docs/Runasmid-Handbuch-EN-2.0.odt)

### Beta status

Tested on Zorin OS 18 Pro, GIMP 3.2.2 and Brother MFC-L3710CW with SANE-AirScan. Other Linux distributions, GIMP versions and scanner models are beta-test targets, not verified compatibility claims. Flatpak has not been tested.

## Deutsch

RÚNASMID Scan ist ein kostenloses Open-Source-Scanner-Plug-in für native GIMP-3-Installationen unter Linux auf Basis von SANE. Dokumente und Bilder lassen sich damit direkt in GIMP scannen.

- Flachbett-Vorschau mit präziser oder automatischer Inhaltsauswahl
- Helligkeit, Kontrast, Gamma, Schwarz-/Weißpunkt und SW-Schwelle
- Gerätespezifische Scanparameter und Kalibrierung
- Stapelscans per Dokumenteneinzug, sofern vom Gerät unterstützt
- Deutsche und englische Oberfläche, Hilfe und Handbücher
- Heimdall-Installer mit Aktualisierung, Sicherung, Wiederherstellung und Paketprüfung

### Herunterladen und installieren

Im Bereich **Releases** dieses Repositorys das Installationspaket `Runasmid-Scan-2.0-Beta-10.zip` herunterladen (nicht das automatisch erzeugte Quellcodearchiv). Eine optionale SHA-256-Prüfsummendatei steht daneben bereit.

Das vollständige ZIP in einen eigenen Ordner entpacken, GIMP schließen, dort ein Terminal öffnen und ausführen:

```bash
bash start.sh
```

Installieren oder Aktualisieren wählen, dann GIMP starten und **Datei → Scannen …** öffnen.

[Deutsches Benutzerhandbuch (PDF)](docs/Runasmid-Handbuch-DE-2.0.pdf) · [Bearbeitbare ODT](docs/Runasmid-Handbuch-DE-2.0.odt)

### Beta-Status

Getestet unter Zorin OS 18 Pro, GIMP 3.2.2 und Brother MFC-L3710CW mit SANE-AirScan. Weitere Linux-Distributionen, GIMP-Versionen und Scannermodelle werden in der öffentlichen Beta erprobt. Flatpak ist nicht getestet.

## Source and build / Quellcode und Paketbau

- `plugin/` — scanner source, translations and assets / Scanner-Quellcode, Übersetzungen und Grafiken
- `installer/` — Heimdall installer
- `docs/` — manuals / Handbücher
- `release/` — version and release notes / Version und Versionshinweise

```bash
python3 build_release.py --test
```

Builds the installer ZIP and checksum in `dist/`, automatically refreshes and verifies Heimdall's payload checksum, and runs its six isolated installer tests.
Erstellt das Installations-ZIP und die Prüfsumme in `dist/`, aktualisiert und prüft automatisch Heimdalls Paketprüfsumme und führt die sechs isolierten Installer-Tests aus.

The built artifact is for testing before release. Only the tested, published installer ZIP should be used by end users.
Das gebaute Paket dient der Prüfung vor einer Veröffentlichung. Für Anwender ist das getestete, veröffentlichte Installations-ZIP vorgesehen.

## Feedback / Rückmeldungen

Please report issues in GitHub Issues or at development@runasmid.de. Include your scanner model, Linux and GIMP versions, the error message and steps to reproduce it. Please do not include private documents or unrelated personal information.

Fehlerberichte bitte über GitHub Issues oder an development@runasmid.de mit Scannermodell, Linux-/GIMP-Version, Fehlermeldung und nachvollziehbaren Schritten. Bitte keine privaten Scanvorlagen oder unnötigen persönlichen Daten mitsenden.

## Licenses / Lizenzen

- Program code / Programmcode: GPL-3.0-or-later — [COPYING](COPYING).
- Manuals / Handbücher: CC BY-SA 4.0 — [LICENSE-DOCS.md](LICENSE-DOCS.md).
- Branding / Markengrafiken: [BRANDING.md](BRANDING.md).
- Third-party components / Fremdkomponenten: [THIRD-PARTY.md](THIRD-PARTY.md).
- [Authors / Entwickler](AUTHORS.md) · [Credits / Danksagungen](CREDITS.md).

**[Support the Forge](https://ko-fi.com/runasmid)** — voluntary support only / rein freiwillige Unterstützung. All features remain free / Alle Funktionen bleiben kostenlos.
