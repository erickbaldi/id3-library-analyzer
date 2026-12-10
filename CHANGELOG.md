## 0.3.0 - 2026-12-10

### Added
- Test automatici della scansione incrementale.
- Verifica che i file invariati non vengano riletti da Mutagen.
- Verifica della rilettura di file modificati e nuovi.
- Test di protezione dai falsi MISSING in caso di errori CIFS.

### Tests
- Suite automatica: 13 test superati.

# Changelog

## 0.2.0 - 2026-12-10

### Added
- Stato delle scansioni: RUNNING, COMPLETED, PARTIAL e FAILED.
- Migrazione SQLite compatibile con il database precedente.
- Controllo MISSING indipendente per libreria.
- Inclusione delle directory nascoste.
- Rilevamento delle directory simboliche e scansioni incomplete.
- Protezione dai falsi MISSING in caso di errori ID3.
- Aggregazione anomalie tramite SQLite JSON1.
- Test di sicurezza per errori, migrazioni e completezza.

### Safety
- Registrazione delle eccezioni impreviste nelle sessioni.
- Nessuna modifica automatica ai file musicali.

## 0.1.0 - 2026-12-10

### Added
- Inventario ID3 di ERICK1 ed ERICK2.
- Database SQLite incrementale.
- Scansione read-only con Mutagen.
- Esclusione del payload binario APIC dall'inventario JSON.
- Integrazione MusicBrainz per matching e confronto delle tracklist.
- Pianificazione separata dall'applicazione delle modifiche.
- Backup SHA256 prima delle modifiche ai file.
- Applicazione controllata e verifica indipendente.
- Supporto MusicBrainz Recording ID tramite UFID.
- Aggiornamento selettivo dell'inventario SQLite.
- Test automatici per APIC, payload binari e UFID.

### Operational milestones
- Inventario completato: 193933 record.
- 52 TPOS verificati e normalizzati.
- 30 file aggiornati con identificativi MusicBrainz.
- 64 Recording MBID applicati e verificati.
- Database aggiornato senza riscrivere gli MP3 durante
  l'aggiornamento dell'inventario.

## 0.4.0 - 2026-12-10
### Added
- Report diagnostico anche in caso di errore o interruzione.
- Gestione controllata dei segnali SIGTERM e SIGINT.
- Segnalazione delle scansioni precedenti rimaste RUNNING.
- Test di regressione per interruzione e report di errore.
