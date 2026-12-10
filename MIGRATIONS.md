# Database migrations

Schema attuale iniziale: tabella `files` e tabella `scan_runs`.

Ogni modifica futura allo schema deve:
1. avere un numero di versione;
2. essere accompagnata da una migrazione ripetibile;
3. prevedere backup SQLite verificato;
4. essere testata su una copia;
5. registrare versione precedente e nuova;
6. preservare i dati esistenti.

Non modificare manualmente il database operativo senza backup.
