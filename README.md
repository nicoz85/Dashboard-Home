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
5. **Cielo di stasera** — Luna (fase, sorge/cala), pianeti dopo il
   tramonto, prossimo passaggio visibile della Stazione Spaziale e
   prossimo sciame di stelle cadenti (calcoli locali, dati orbitali
   CelesTrak).
6. **Stelle** — mappa circolare sempre scura delle costellazioni sopra
   Como in questo momento, calcolata in locale: nord in alto, est a
   sinistra e ovest a destra come guardando in su, nomi solo delle
   costellazioni principali, colonna laterale con data/ora e quelle
   che si vedono meglio adesso, Luna e pianeti se sopra l'orizzonte.
   Stelle brillanti J2000 in selezione manuale del progetto (non il
   catalogo HYG), linee tradizionali. Accendibile/spegnibile in
   Config → Pagine → Pagina Stelle; entra in scorrimento automatico
   e modalità quadro serale. La scheda Cielo resta separata.
7. **Calendario** — agenda e festività italiane calcolate in locale,
   Sant'Abbondio e Sant'Ambrogio compresi. Google non ancora collegato:
   lo dichiara, senza dati demo.
8. **Attività** — lista da fare locale, aggiunta/spunta/eliminazione dal touch.
9. **Config** — pagine e webcam attive, sfondo Automatico/E-ink/Nero,
   luminosità, attenuazione serale e standby, verifiche delle fonti in
   parole semplici, versione e aggiornamento, uscita al desktop.

Niente popup da ufficio, niente traffico, niente scansioni di rete:
solo fonti ufficiali gratuite senza chiavi (Open-Meteo, ARPA Lombardia,
Valtline Webcam), ognuna dichiarata con orario di aggiornamento.
Attenuazione dalle 22:30, standby 23:30–07:00 con risveglio al tocco
o automatico alle 07:00. Anche lo standby di fine Modalità quadro si
chiude da solo all'ora di fine standby, pure se lo standby serale è
disattivato.

Grafica e-ink: grigio carta opaco, mai bianco luminoso, nero di notte.

Se il programma sul Raspberry non risponde non compare nessun avviso
sopra le pagine: i dati precedenti restano a schermo (ogni sezione
dichiara fonte e orario) e la dashboard riprova da sola ogni
15 secondi. Config e i tre puntini (manutenzione, uscita al desktop)
restano sempre accessibili.

## Come è fatta

- Backend Python 3, solo libreria standard, ascolta solo su 127.0.0.1:8767.
- Frontend HTML/CSS/JavaScript senza framework, Chromium kiosk.
- Configurazione e attività solo sul Raspberry, mai su GitHub.
- Indicatore **Online/Offline** in alto a destra nella home, pallino
  verde/rosso e scritta visibile, controllo vero ogni 30 secondi.
- Niente avvio automatico: si lancia solo dal collegamento **Dashboard
  Home** sul desktop, così sullo stesso Raspberry si sceglie quale
  dashboard aprire. Installazione, aggiornamento e collegamento
  disabilitano il servizio al boot e rimuovono gli autostart vecchi;
  se il backend non risponde, il collegamento lo ripara e lo avvia
  prima di aprire Chromium (mai pagina morta su 127.0.0.1:8767).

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
