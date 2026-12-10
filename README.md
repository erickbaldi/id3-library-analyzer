# ID3 Library Analyzer

Analisi e normalizzazione controllata dei tag ID3, con MusicBrainz
come riferimento principale.

## Piattaforma
- DietPi / Linux
- Python >= 3.10
- Mutagen e SQLite
- MusicBrainz Web Service
- Librerie CIFS ERICK1 ed ERICK2

## Architettura
- Software: `/opt/id3-library-analyzer`
- ERICK1: `/mnt/music1`
- ERICK2: `/mnt/music2`
- Database e report: HDD USB `/mnt/nfs_client`

## Installazione
```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -q
```

## Audit
```bash
.venv/bin/id3-analyzer scan --config config/library.json
```

La CLI attuale espone esclusivamente la scansione.

## Sicurezza
1. Audit read-only.
2. Nessuna modifica MP3 senza piano approvato.
3. Backup preventivo e verifica SHA256.
4. Applicazione atomica e verifica indipendente.
5. Aggiornamento selettivo dell'inventario.
6. Nessuna serializzazione del payload APIC.
7. Database, report, cache e credenziali esclusi da Git.

## Documentazione
- `CHANGELOG.md`: cronologia versioni.
- `DECISIONS.md`: decisioni architeturali.

- `MIGRATIONS.md`: evoluzione database.
- `docs/ARCHITECTURE.md`: pipeline e storage.

Gli script storici non costituiscono un'interfaccia software pubblica stabile.
