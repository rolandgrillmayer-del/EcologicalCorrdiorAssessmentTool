# WildlifeCorridorAssessment.py

![QGIS](https://img.shields.io/badge/QGIS-3.28%2B%20%7C%203.44%20LTR-589632?logo=qgis&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10%2B%20(QGIS%20Bundled)-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-GPL--3.0-blue.svg)
![Dependencies](https://img.shields.io/badge/External%20Dependencies-None-brightgreen)

QGIS Processing Toolbox Skript zur automatisierten Bewertung wildökologischer Korridore entlang modellierter Migrationsachsen (**LCP / NLCC**).

Das Werkzeug baut auf den Ergebnissen des vorgelagerten Skripts *„Modellierung funktionaler Habitat-Korridore in QGIS (Linkage Pathways – Gruppierte Kerngebiete)“* auf und bewertet die räumliche Durchlässigkeit sowie die reale Korridorbreite unter Berücksichtigung von Siedlungsbarrieren.

---

## Inhaltsverzeichnis

- [Funktionen](#funktionen)
- [Voraussetzungen & Installation](#voraussetzungen--installation)
- [Eingabeparameter](#eingabeparameter)
- [Ausgabeparameter](#ausgabeparameter)
- [Verarbeitungslogik](#verarbeitungslogik)
- [Attributschema & Styling](#attributschema--styling)
- [Ausgabebeispiele](#ausgabebeispiele)
- [Technische Hinweise](#technische-hinweise)

---

## Funktionen

- **Gleichmäßige LCP-Segmentierung:** Unterteilt `LineString`- und `MultiLineString`-Geometrien des Optimalen Pfads (Least-Cost Path, LCP) in Abschnitte definierbarer Länge.
- **Realistische Querschnittsmessung:** Ermittelt im konfigurierbaren Messintervall (Standard: `10 m`) standardmäßig die **Gesamtbreite senkrecht zur geglätteten Achse (`Links + Rechts`)** und bildet den arithmetischen Mittelwert je Segment.
- **Automatischer Siedlungs-Override:** Schneidet ein LCP-Segment einen Siedlungskörper aus der Siedlungsumhüllenden, wird `Korridorbreite` automatisch auf `0.0 m` (`Undurchlässiger Korridorbereich (Barriere)`) gesetzt. Der gemessene Wert bleibt im Attribut `Breite_NLCC` erhalten.
- **Optionale Polygon-Segmentierung:** Teilt den durch `CWD_CUTOFF` begrenzten NLCC-Korridor hochperformant im Rasterraum (Voronoi-Zuweisung über euklidische Distanztransformation), polygonisiert ihn über GDAL und überträgt alle Segmentattribute.
- **Automatisches 4-Klassen-Styling:** Färbt Linien- und Polygon-Output automatisch mit identischen Grenzwerten, Klassennamen und einem kontinuierlichen Rot-Grün-Verlauf.

---

## Voraussetzungen & Installation

### Voraussetzungen
- **QGIS 3.x** (Processing Toolbox / PyQGIS)
- Standardmäßig in QGIS enthaltene Python-Bibliotheken:
  - `numpy`
  - `scipy` (`scipy.ndimage.distance_transform_edt`)
  - `osgeo` (`gdal`, `ogr`, `osr`)
- Projiziertes, metrisches Koordinatenbezugssystem (z. B. `EPSG:31254` oder `EPSG:31287`) für das NLCC-Raster empfohlen.

### In QGIS einbinden
1. `WildlifeCorridorAssessment.py` in einen lokalen Ordner speichern (oder direkt in den QGIS-Skriptordner kopieren: `profiles/default/processing/scripts/`).
2. In QGIS die **Verarbeitungswerkzeugkiste** öffnen.
3. Über das **Python-Symbol → Skript aus Datei hinzufügen...** die Datei `WildlifeCorridorAssessment.py` auswählen.
4. Das Werkzeug erscheint anschließend unter **Skripte → Lebensraumvernetzung → Bewertung Wildökologischer Korridor (LCP / NLCC)**.

---

## Eingabeparameter

| Parameter-Key | Beschriftung im Dialog | Typ | Pflicht | Standardwert | Beschreibung / Optionen |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `INPUT_LCP` | Optimaler Pfad (Least-Cost Path, LCP) | `Line` | Ja | – | `LineString` oder `MultiLineString` |
| `INPUT_NLCC` | Normierter Korridor (NLCC) | `Raster` | Ja | – | Einband-Raster (Band 1), nordorientiert |
| `INPUT_SETTLEMENT` | Siedlungsumhüllende (Siedlungskörper) | `Polygon` | Ja | – | Polygon-Layer für Barrieren-Erkennung |
| `WIDTH_METHOD` | Berechnungsmethode für Korridorbreite | `Enum` | Ja | `0` | `0`: Gesamtbreite senkrecht (`Links + Rechts`)<br>`1`: 2 × kürzester Kantenabstand<br>`2`: Einseitiger Mindestabstand |
| `SEGMENT_LENGTH` | Segmentlänge (Meter) | `Double` | Ja | `100.0` | `minValue: 1.0` |
| `SAMPLE_INTERVAL` | Messintervall für mittlere Breite (m) | `Double` | Ja | `10.0` | `minValue: 0.1` (Validierung: `> 0`) |
| `TANGENT_WINDOW` | Glättungsfenster Achsenrichtung (m) | `Double` | Ja | `50.0` | `minValue: 1.0` (bei `WIDTH_METHOD = 0`) |
| `MAX_SIDE_DIST` | Max. Suchdistanz je Seite (Meter) | `Double` | Ja | `1500.0` | `minValue: 10.0` (bei `WIDTH_METHOD = 0`) |
| `CWD_CUTOFF` | Korridor-Breite (CWD Cutoff) | `Double` | Ja | `20000.0` | `minValue: 0.0` (`NLCC <= CWD_CUTOFF`) |
| `CREATE_POLYGONS` | NLCC-Korridorpolygone erzeugen | `Boolean` | Ja | `True` | `True` / `False` |
| `CLASS_1_MAX` | Grenze Klasse 1: Undurchlässig bis (m) | `Double` | Ja | `100.0` | `minValue: 0.0` |
| `CLASS_2_MAX` | Grenze Klasse 2: Teildurchlässig bis (m) | `Double` | Ja | `300.0` | `minValue: 0.0` |
| `CLASS_3_MAX` | Grenze Klasse 3: Durchlässig bis (m) | `Double` | Ja | `600.0` | `minValue: 0.0` (darüber: Ungestört) |

---

## Ausgabeparameter

| Parameter-Key | Beschriftung im Dialog | Typ | Optional | Hinweis |
| :--- | :--- | :--- | :---: | :--- |
| `OUTPUT` | Bewerteter Korridor (LCP-Segmente) | `LineString` | Nein | CRS wie `INPUT_LCP`; Originalfelder + 12 Bewertungsfelder |
| `OUTPUT_POLYGONS` | Bewerteter Korridor (NLCC-Polygone) | `Polygon` | Ja | Nur wenn `CREATE_POLYGONS = True`; 11 Bewertungsfelder |

---

## Verarbeitungslogik

1. **Korridor-Maskierung:** Band 1 des NLCC-Rasters wird geladen (`NaN` und `NoData` werden ignoriert) und über `NLCC <= CWD_CUTOFF` maskiert.
2. **Breitenberechnung:**
   - **Methode `0` (Standard):** An jedem Messpunkt (`0, SAMPLE_INTERVAL, …`) wird die geglättete Tangente über `±TANGENT_WINDOW` bestimmt und entlang der Normalen links und rechts vektorisiert abgetastet (`ray_step` zwischen `0.5 m` und `5.0 m`). Die Gesamtbreite ergibt sich aus `d_Links + d_Rechts`.
   - **Methode `1` / `2`:** Einmalige euklidische Distanztransformation (`distance_transform_edt`) zur nächstgelegenen Korridor-Außengrenze (wahlweise `2 × d_edt` oder `d_edt`).
3. **Siedlungsprüfung:** Relevante Siedlungspolygone werden auf den gepufferten LCP-Extent vorgefiltert, über `QgsSpatialIndex` und vorbereitete GEOS-Geometrien geprüft und bei Schnitt automatisch als Barriere (`Korridorbreite = 0.0`, `Siedlung = 1`) klassifiziert.
4. **Optionale Polygon-Segmentierung:** Die LCP-Segmente werden mit ihrer `Segment_ID` rasterisiert (`ALL_TOUCHED=TRUE`). Über `distance_transform_edt(..., return_indices=True)` erhält jedes Korridor-Pixel die `Segment_ID` des nächstgelegenen Segments (Voronoi / Normalen-Grenze) und wird einmalig mit `gdal.Polygonize` vektorisiert.

---

## Attributschema & Styling

### Attributfelder

| Feldname | Datentyp | `OUTPUT` (Linie) | `OUTPUT_POLYGONS` | Bedeutung |
| :--- | :--- | :---: | :---: | :--- |
| *(Originalfelder)* | *(variabel)* | Ja | Nein | Unveränderte Felder aus `INPUT_LCP` |
| `Segment_ID` | `Int` | Ja | Ja | Fortlaufende eindeutige Segmentnummer (ab `1`) |
| `Segment_m` | `Double` | Ja | Nein | Tatsächliche Segmentlänge in Metern |
| `Messpunkte` | `Int` | Ja | Ja | Anzahl der ausgewerteten Stützpunkte |
| `Korridorbreite` | `Double` | Ja | Ja | Maßgebliche Breite in m (`0.0` bei Siedlungsschnitt) |
| `Breite_NLCC` | `Double` | Ja | Ja | Unveränderter gemessener NLCC-Mittelwert in m |
| `Breite_Links` | `Double` | Ja | Ja | Mittlere Distanz in m links der Achse |
| `Breite_Rechts` | `Double` | Ja | Ja | Mittlere Distanz in m rechts der Achse |
| `Breite_Min_Seite` | `Double` | Ja | Ja | Kleinster einseitiger Abstand (Engstellen-Indikator) |
| `Breite_Min` | `Double` | Ja | Ja | Kleinste gemessene Gesamtbreite im Segment (m) |
| `Breite_Max` | `Double` | Ja | Ja | Größte gemessene Gesamtbreite im Segment (m) |
| `Siedlung` | `Int` | Ja | Ja | `1` = Schnitt mit Siedlung, `0` = kein Schnitt |
| `Bewertung` | `String(60)` | Ja | Ja | Textuelle Bewertungsklasse |

### 4-Klassen-Style (`postProcessAlgorithm`)

| Klasse | Wertebereich (Default) | Klassenname (`Bewertung`) | Farbe (Hex / RGB) |
| :---: | :--- | :--- | :--- |
| **1** | `0.0 – 100.0 m` *(oder Siedlung = 1)* | Undurchlässiger Korridorbereich (Barriere) | `#d7191c` / `RGB(215, 25, 28)` |
| **2** | `100.0 – 300.0 m` | Teildurchlässiger Korridorbereich | `#fdae61` / `RGB(253, 174, 97)` |
| **3** | `300.0 – 600.0 m` | Durchlässiger Korridorbereich | `#a6d96a` / `RGB(166, 217, 106)` |
| **4** | `> 600.0 m` | Ungestörter Korridorbereich | `#1a9641` / `RGB(26, 150, 65)` |

- **Linien:** Strichstärke `1.4`, `capstyle: flat`, `joinstyle: round`
- **Polygone:** Ohne Umrandung (`outline_style: no`), Deckkraft `0.6` (60 %)

---

## Ausgabebeispiele

### LCP-Segmente (`OUTPUT`)

| corr._id | Segment_ID | Segment_m | Messpunkte | Korridorbreite | Breite_NLCC | Breite_Links | Breite_Rechts | Breite_Min_Seite | Breite_Min | Breite_Max | Siedlung | Bewertung |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| 1 | 1 | 100.00 | 11 | 705.80 | 705.80 | 420.50 | 285.30 | 251.20 | 668.40 | 742.10 | 0 | Ungestörter Korridorbereich |
| 1 | 2 | 100.00 | 11 | 557.30 | 557.30 | 374.10 | 183.20 | 162.50 | 521.00 | 594.80 | 0 | Durchlässiger Korridorbereich |
| 1 | 3 | 100.00 | 11 | 241.00 | 241.00 | 148.40 | 92.60 | 68.00 | 198.50 | 286.30 | 0 | Teildurchlässiger Korridorbereich |
| 1 | 4 | 100.00 | 11 | 0.00 | 217.00 | 112.80 | 104.20 | 84.50 | 185.00 | 252.40 | 1 | Undurchlässiger Korridorbereich (Barriere) |
| 1 | 5 | 42.50 | 6 | 82.80 | 82.80 | 44.20 | 38.60 | 29.00 | 65.50 | 96.20 | 0 | Undurchlässiger Korridorbereich (Barriere) |

### Verarbeitungsprotokoll

```text
Lade NLCC-Raster und erstelle Korridor-Maske...
Lade Siedlungsumhüllende und erstelle räumlichen Index...
Siedlungsindex erstellt: 18 relevante Siedlungspolygone geladen.
Segmentiere LCP (100.0 m), Methode 'Gesamtbreite senkrecht (Links + Rechts)', Messintervall 10.0 m...
Rasterisiere LCP-Segmente und teile Korridor im Rasterraum...
Polygonisiere segmentierten Korridor...
Fertig: 5 LCP-Segmente (1 wegen Siedlungsschnitt als undurchlässig eingestuft) und 5 Korridor-Polygone erzeugt.
```

---

## Technische Hinweise

- **GeoPackage statt Shapefile:** Mehrere Feldnamen (`Korridorbreite`, `Breite_NLCC`, `Breite_Links`, `Breite_Rechts`, `Breite_Min_Seite`) sind länger als 10 Zeichen. Für dauerhafte Ergebnisse sollte **GeoPackage (`.gpkg`)** verwendet werden.
- **Koordinatensystem:** Unterschiedliche CRS zwischen LCP, NLCC und Siedlungsumhüllender werden intern transformiert. Für verlässliche Meterwerte sollte das NLCC-Raster in einem projizierten metrischen CRS vorliegen.
- **Siedlungs-Override:** Die Barrieren-Prüfung greift ausschließlich bei Schnitt der **LCP-Achse** mit `INPUT_SETTLEMENT`.
- **Abbildungen:** Die erzeugten Diagramme (Ablaufdiagramm & Algorithmus-Prinzip) können bei Bedarf in einem Ordner `docs/` abgelegt und hier über `![Ablaufdiagramm](docs/ablaufdiagramm.png)` eingebunden werden.


### License

This project is licensed under the **GNU General Public License v3.0 (GPL-3.0)**, matching QGIS plugin and Processing script licensing requirements. See the [`LICENSE`](LICENSE) file for full terms.
```

