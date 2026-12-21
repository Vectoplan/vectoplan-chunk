# Gelände und Gewässer: Datenweg und Korrektur

Stand: 18.09.2026.

## Zusammenspiel

Der GeoServer-Orchestrator stellt freigegebene DGM-Releases über `terrain-grid`
bereit. `vectoplan-chunk` transformiert die Projektkoordinaten über den Earth-Frame,
berechnet eine kontinuierliche Oberfläche und leitet daraus bearbeitbare Zellen ab.
Spalten-, Chunk- und Regionscaches sind Ableitungen; Snapshots und Command-Events
bleiben die Wahrheit für Benutzeränderungen. Der Editor normalisiert die Antworten,
lädt anhand der Höhenintervalle auch vertikale Chunks und kompiliert Geometrie im
bestehenden Worker. Kollision und Auswahl verwenden dieselben geschnittenen Zellen.
CAD/Core und die Objektbefehle bleiben unabhängig von visuellen Detailstufen.

## Warum die Böschung Löcher und harte Kanten hatte

`surface-shell.v1` behielt bisher fünf Zellen unter dem höchsten Eckpunkt jeder
Spalte. Bei einer steilen Schräge gehörten auch tiefere Zellen zur sichtbaren
Oberfläche. Sie wurden als implizites Erdreich übertragen und nicht gezeichnet.
Die Schale reicht jetzt bis unter den niedrigsten Eckpunkt; alle geschnittenen
Oberflächenzellen bleiben erhalten. Das minimale Streaming-Höhenintervall enthält
ebenfalls den niedrigsten Eckpunkt, auch wenn dieser zwischen Spalten liegt.

Die DGM-Abfrage liefert nächste Messpunkte. Der Generator rekonstruiert daraus ein
weltweit ausgerichtetes Raster mit zwei zusätzlichen Samples pro Rand und dem
positiven Filter `[1,4,6,4,1] / 16` in beiden Achsen. Bei der Standardauflösung
entspricht das einem Radius von zwei Metern. Ebenen bleiben erhalten; der Filter
überschwingt nicht. Höhen und Normalen benachbarter Chunks verwenden identische
Eingaben, auch bei negativen Adressen und einer Auflösung, die nicht in 16 aufgeht.
Das ist eine geglättete Ableitung, keine zusätzliche Vermessungsgenauigkeit.

Der Editor verwendet die gemeinsamen Normalen nur für die Geländeoberseite.
Verdeckte Innenflächen der geschnittenen Zellen entfallen. Freigelegte Seiten nach
einem Abbau bleiben sichtbar; Picking und Kollisionskörper bleiben geschlossen.

Generator v6, Chunkcache v7, Spaltencache v5 und Rendercompiler v8 invalidieren
veraltete Ableitungen. Bereits bearbeitete Snapshots werden nur bei vollständigem
Nachweis der Änderungshistorie abgeleitet aktualisiert. Geschützte Zellen bleiben
erhalten; ein GET schreibt keine neue Projektfassung. Bei unvollständiger Historie
bleibt der alte Snapshot unverändert. Ohne gemeinsame Ankerhöhe wird kein eigener
Höhenursprung pro Chunk erfunden; der vorhandene Fallback übernimmt.

## Gewässer

Die Standard-Overlays enthalten jetzt:

- `watercourses`: WFS `public:hochwassergefahren`, ausschließlich Linien mit
  `TEMPLATE=Watercourse` oder `Rwseggeom` beziehungsweise eindeutiger Gewässersemantik.
  Die reale Berliner Quelle liefert unter anderem Spree und Kupfergraben mit
  `Rwseggeom`. Hochwassergrenzen sind keine permanenten Wasserflächen.
- `water-areas`: WFS `public:flurstuecke`, ausschließlich ausdrücklich als Gewässer
  klassifizierte Polygone. Inseln/Innenringe bleiben bei Clipping und serverseitiger
  Triangulation ausgespart. Allgemeine `AX_Flurstueck`-Datensätze werden nicht gefüllt.

Flusslinien erscheinen seit `river-corridor.v2` als zusammenhängende triangulierte
Uferprofile. `width_m`, `width`, `breite_m` oder `breite` liefern die Breite, sofern
vorhanden. Sonst werden entlang der Achse Querprofile im umschließenden Flurstück
gesucht. Zwei gegenüberliegende Grenzen begrenzen die Breite konservativ auf den
näheren Rand (höchstens 128 m). Eine Achse auf einer Grenze oder fehlende beidseitige
Begrenzung liefert keine Uferinformation. Ein gewichteter Median innerhalb von
64 Welteinheiten und anschließende positive Glättung verbinden die Breiten; dadurch
verengt ein kurzes Straßenflurstück den Fluss nicht auf ein dünnes Referenzband.
Nur ohne verwertbare Nachbarprofile gilt eine **geschätzte Breite von sechs Metern**.
Die Herkunft steht als `parcel-profile-interpolation` beziehungsweise
`estimated-centerline-width` unter `source.widthSources`.

Die Profile liegen auf einem weltbezogenen 8er-Raster entlang der dominanten Achse
jedes Quellsegments und enthalten zusätzlich dessen Knicke. Sie werden vor dem
Clipping erzeugt. Es gibt keine runden Abschlüsse pro Segment oder Chunk mehr.
Ein 256 Einheiten breiter Abfrage-Halo erfasst Nachbarprofile und Ufer außerhalb
der angefragten Kachel. Mit den Dreiecken übertragene Achsenpunkte bestimmen deren
Höhe; Wasser steigt deshalb nicht über die äußeren Bankvertices die Böschung hoch.
Es wird weiterhin kein ganzes Flurstück aufgrund eines Linientreffers gefüllt.
Der Wasserspiegel wird aus dem geladenen Gelände interpoliert und leicht
angehoben; er ist kein gemessener Pegel. Flächige
Gewässer folgen ebenfalls der Geländeableitung. Exakte Uferbreiten, konstante
Seepegel und hydraulische Fließsimulation benötigen zusätzliche Fachattribute.

Die derzeit untersuchten Berliner Flurstücke tragen keine Wasserklassifikation.
Die Gewässerachse allein berechtigt nicht dazu, ein ganzes angeschnittenes
Grundstück zu fluten. Klassifizierte Gewässerflächen werden automatisch genutzt,
sobald die veröffentlichte Quelle sie liefert. Die Overlays besitzen keine
Voxelbelegung und verändern weder Gebäude noch Kollision oder Benutzerbefehle.
Pro-Welt-Ersatzkonfigurationen für Overlays behalten ihre bestehende Priorität.

WFS-Abfragen sind räumlich und mengenmäßig begrenzt. Flurstücksgrenzen und
Wasserklassifikation teilen kurzlebige Quellantworten (höchstens 128 Antworten mit
je höchstens 256 KiB serialisierter Größe). Bestehende Ablauf-, Fehler- und
Invalidierungsregeln gelten weiter. Wassermeshes verwenden den vorhandenen
kooperativen Overlay-Aufbau und dessen Freigabe, keine zusätzliche Animationsschleife.

## Brückenplatzhalter

`bridge-placeholders` verknüpft WFS `public:strassendaten` mit den klassifizierten
Flussachsen. Bei einer Kreuzung wird entlang der Straßentangente das Querprofil der
abgeleiteten Wasserfläche geschnitten. Ein rechteckiges Deck reicht bis zwei
Welteinheiten hinter beide geschätzten Ufer. Eine Breitenangabe der Quelle hat
Vorrang; sonst wird vorläufig eine sechs Einheiten breite Straße angenommen.
Nahezu parallele Verläufe, bloße Achsenberührungen und ausdrücklich gekennzeichnete
Tunnel, Fähren und Furten werden ausgeschlossen. Die untersuchte Berliner Quelle
liefert nur `fid`, keine Brücken-, Tunnel-, Breiten- oder Höhenattribute: die
Kreuzungen sind daher Kandidaten (`inferred-road-water-crossing`, `surveyed:false`).
Getrennte parallele Fahrbahnachsen können mehrere Decks derselben Brücke ergeben.

Der Editor bildet einen waagerechten, 0,8 Einheiten dicken Platzhalter oberhalb
beider geladenen Ufer und des Wassers. Fehlt ein Auflager, wartet er auf dessen
Gelände; dessen Eintreffen invalidiert die Darstellung. Dieselbe Deck-ID aus
mehreren Chunks wird nur einmal gezeichnet. Geometrieänderungen und Dispose laufen
über den bestehenden kooperativen Aufbau mit Abhängigkeitsprüfung. Die Decks sind
rein visuell: keine Kollisionskörper, Bauteilbefehle oder vermessenen Brückenmodelle.

Backend-Arbeit bleibt begrenzt: höchstens 20.000 Quellvertices je Fluss-/Straßenlauf,
4.096 Flussprofile und 512 Brücken je Quellfenster; jeweils 32 kurzlebige Einträge
für Profile und Decks. Räumliche Indizes begrenzen Kreuzungsprüfungen. Benachbarte
Chunks teilen diese Ableitungen. Grenzen werden als `stats.limited` ausgewiesen.

## Karte und Prüfung

Die 3D-SceneRuntime des Editors verwendet ausdrücklich den normalen OSM-Provider.
Sie startet dort keine OpenLayers-Texturbridge mehr. Die Kartenpräferenz von
OpenLayers und der CAD-Bridge wird dadurch nicht umgeschrieben.

Regressionen prüfen steile Flächen über mehrere Höhenchunks, identische Randhöhen
und Normalen, erhaltene Ebenen, ausbleibende Überschwinger, fehlende Ankerdaten,
Cache-Wiederverwendung, geschützte Änderungen, Gewässerklassifikation, Breiten,
Inseln sowie Mesh-Ersetzung und Freigabe. Die vollständige Frontend-Prüfung läuft
mit der in `package.json` verlangten Node-Version; das systemweite Node 18 reicht
für den vorhandenen Rendercache-/Vite-Vertrag nicht aus.
