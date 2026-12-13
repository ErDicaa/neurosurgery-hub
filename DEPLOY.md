# Come pubblicare Neurosurgery Hub online (Gratis, per PC, iPhone e Android)

La strada più semplice, veloce e gratuita per permettere a te e a qualsiasi neurochirurgo di **installare e aprire Neurosurgery Hub da PC, Mac, iPhone e Android** è pubblicarla come **Web App + PWA** (senza dover pagare 99$/anno per Apple Developer né attendere l'approvazione degli store).

## Passaggio 1 — Carica il progetto su GitHub
1. Crea un repository (anche privato) su [GitHub](https://github.com/new) chiamato `neurosurgery-hub`.
2. Dalla cartella `C:\Users\dicar\.gemini\antigravity\scratch\neurosurgery-hub`:
   ```powershell
   git init
   git add .
   git commit -m "Initial Neurosurgery Hub release"
   git branch -M main
   git remote add origin https://github.com/TUO-USERNAME/neurosurgery-hub.git
   git push -u origin main
   ```

## Passaggio 2 — Database gratuito (Supabase)
1. Crea un progetto gratuito su [Supabase](https://supabase.com).
2. Vai su **Project Settings -> Database -> Connection string (URI)** e copia la stringa `postgresql://...` (sostituendo la tua password).

## Passaggio 3 — Pubblica l'app online (Render)
1. Vai su [Render](https://render.com) -> **New -> Blueprint** (oppure **Web Service** -> Docker) e collega il tuo repository GitHub `neurosurgery-hub`.
2. Render rileva automaticamente `Dockerfile` e `render.yaml`.
3. Imposta le variabili d'ambiente:
   - `DATABASE_URL`: la stringa PostgreSQL copiata da Supabase
   - `APP_TIMEZONE`: `Europe/Rome`
   - `DAILY_SYNC_HOUR`: `7`
   - `DAILY_SYNC_MINUTE`: `0`
   - `CRON_SECRET`: una stringa segreta a tua scelta
   - *(Opzionale)* `GEMINI_API_KEY`: per sintesi LLM native con Gemini 2.5 Flash
   - *(Opzionale)* `RESEND_API_KEY`: per l'invio reale del digest email alle 07:00
4. Clicca **Deploy**: in 2-3 minuti avrai il tuo URL pubblico (es. `https://neurosurgery-hub.onrender.com`).

## Passaggio 4 — Aggiornamento automatico garantito ogni mattina alle 07:00
Nel repository GitHub è già incluso il workflow `.github/workflows/daily-0700-sync.yml` che gestisce automaticamente sia l'ora solare (CET) sia l'ora legale (CEST) in Italia.
1. Su GitHub vai su **Settings -> Secrets and variables -> Actions -> New repository secret**.
2. Aggiungi:
   - `APP_BASE_URL` = `https://neurosurgery-hub.onrender.com` (il tuo URL Render)
   - `CRON_SECRET` = lo stesso valore impostato su Render.

## Come la "scaricano" colleghi e utenti su Telefono e PC
- **iPhone / iPad (Safari)**: apri il link -> tocca **Condividi** -> **Aggiungi alla schermata Home**. Appare subito con l'icona squircle di Neurosurgery Hub e si apre a schermo intero come un'app nativa.
- **Android (Chrome)**: apri il link -> tocca il pulsante **Install App** in alto a destra (o *Installa app* dal menu).
- **PC / Mac (Chrome o Edge)**: apri il link -> clicca **Install App** in alto a destra -> l'app si installa tra le applicazioni del computer con la propria icona.
