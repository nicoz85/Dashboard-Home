# Dashboard Home

Versione casalinga per Nico e Cristina a Como, su Raspberry Pi con display
touch 800×480. Ispirata a Lario-Wall, ma senza le cose di rete e pensata
per lo schermo piccolo: tutto si fa col touch, senza tastiera.

Pagine, si cambia con swipe o toccando la navigazione in basso:

1. **Home** — orologio grande, data, meteo di Como con min/max, probabilità
   di pioggia, alba e tramonto, prossimi impegni e attività.
2. **Lago e aria** — livello del Lago di Como con tendenza 24 ore (ARPA
   Lombardia), qualità dell'aria, PM, pollini e UV (Open-Meteo CAMS).
3. **Meteo** — oggi in grande con la data e previsione di 7 giorni a Como, ogni riga con la sua data (es. dom 27/12), condizione, min–max e pioggia in percentuale; sabato e domenica evidenziati.
4. **Webcam** — scatti Valtline del lago, una pagina piena per ogni webcam
   selezionata in Config (di default Brunate, Sala Comacina, Tremezzo).
   Solo fotografie aggiornate ogni pochi minuti, niente video.
5. **Calendario** — agenda e festività italiane calcolate in locale,
   Sant'Abbondio e Sant'Ambrogio compresi. Google non ancora collegato:
   lo dichiara, senza dati demo.
6. **Attività** — lista da fare locale, aggiunta/spunta/eliminazione dal touch.
7. **Config** — pagine e webcam attive, sfondo Automatico/E-ink/Nero,
   luminosità, attenuazione serale e standby, verifiche delle fonti in
   parole semplici, versione e aggiornamento, uscita al desktop.

Niente popup da ufficio, niente traffico, niente scansioni di rete:
solo fonti ufficiali gratuite senza chiavi (Open-Meteo, ARPA Lombardia,
Valtline Webcam), ognuna dichiarata con orario di aggiornamento.
Attenuazione dalle 22:30, standby 23:30–07:00 con risveglio al tocco.

Grafica e-ink: grigio carta opaco, mai bianco luminoso, nero di notte.

## Come è fatta

- Backend Python 3, solo libreria standard, ascolta solo su 127.0.0.1:8767.
- Frontend HTML/CSS/JavaScript senza framework, Chromium kiosk.
- Configurazione e attività solo sul Raspberry, mai su GitHub.
- Niente avvio automatico: si lancia dal collegamento **Dashboard Home**
  sul desktop, così sullo stesso Raspberry si sceglie quale dashboard aprire.

## Installazione

Istruzioni complete in [INSTALLAZIONE.txt](INSTALLAZIONE.txt). In breve:

```bash
sudo apt update
sudo apt install -y git python3 chromium
cd
git clone https://github.com/nicoz85/Dashboard-Home.git
cd Dashboard-Home
bash scripts/install.sh
```

Poi tocca il collegamento **Dashboard Home** sul desktop.
Aggiornamento: tre puntini → Verifica repository → Aggiorna e riavvia
(oppure Config → Verifiche → Aggiornamenti dashboard → Aggiorna ora):
le fasi Scarico da GitHub / Riavvio servizio / Aspetto che torni, i
secondi trascorsi, l'esito e le ultime righe di `data/update.log` si
vedono dal touch, senza attesa muta. In alternativa collegamento
**Aggiorna Dashboard Home** sul desktop.
