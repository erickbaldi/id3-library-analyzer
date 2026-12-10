# Architecture Decision Records

## ADR-001 - Database separato dai file musicali
SQLite contiene l'inventario; gli MP3 restano sui volumi ERICK1/ERICK2.

## ADR-002 - Scansione read-only
L'audit non modifica i tag. Ogni scrittura richiede piano,
backup verificato e autorizzazione esplicita.

## ADR-003 - Backup prima delle scritture
Ogni batch conserva una copia verificata SHA256 su HDD USB.

## ADR-004 - MusicBrainz come riferimento
Gli identificativi vengono associati solo dopo matching e
confronto delle tracklist. L'edizione deve essere identificata
prima di assegnare un Release MBID.

## ADR-005 - Identificativi ID3
- Release MBID: TXXX:MusicBrainz Album Id
- Recording MBID: UFID, owner http://musicbrainz.org
- Release Track MBID: TXXX:MusicBrainz Release Track Id

## ADR-006 - Protezione dei dati binari
Il payload APIC e gli altri payload binari non vengono
serializzati nel database.

## ADR-007 - Incrementalità
Si aggiornano solo i record interessati quando è possibile
dimostrare quali file sono cambiati. Evitare scansioni globali
non necessarie.

## ADR-008 - Separazione codice e dati
Database, cache, report, log, credenziali e configurazioni
locali non appartengono al repository Git.
