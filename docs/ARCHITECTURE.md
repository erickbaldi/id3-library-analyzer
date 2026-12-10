# Architecture

## Pipeline

1. Audit read-only dei volumi montati.
2. Inventario ID3 e persistenza SQLite.
3. Clusterizzazione delle anomalie.
4. Matching MusicBrainz e confronto tracklist.
5. Piano CSV con modifiche proposte.
6. Backup dei file originali e verifica SHA256.
7. Applicazione autorizzata.
8. Verifica indipendente dei tag.
9. Aggiornamento selettivo dell'inventario.

## Storage

- Software: `/opt/id3-library-analyzer`
- ERICK1: `/mnt/music1`
- ERICK2: `/mnt/music2`
- HDD USB DietPi: `/mnt/nfs_client`
- Database operativo: `/mnt/nfs_client/id3-library-analyzer-data`
- Report: `/mnt/nfs_client/id3-library-analyzer-reports`
- Recovery: `/mnt/nfs_client/id3-library-analyzer-recovery`

## Safety

- Verificare sempre i mount prima di leggere o scrivere.
- Mantenere i mount read-only durante audit e matching.
- Non applicare modifiche senza autorizzazione.
- Non cancellare backup prima della verifica.
- Non serializzare payload APIC.
- Preferire aggiornamenti incrementali.
