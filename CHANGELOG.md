# Changelog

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
