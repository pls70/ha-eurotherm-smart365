# Modifiche

## Non ancora rilasciata

Questa versione richiede Home Assistant 2026.11 o successivo. La versione 0.1.1 funzionava dalla 2025.1.

### Cosa cambia per chi la usa

- Il pulsante "Scarica dati diagnostici" della pagina dell'integrazione restituisce la configurazione trovata e i valori grezzi dei registri del pannello, senza l'indirizzo IP. Serve per segnalare problemi.
- Le stanze si possono spegnere da Home Assistant. Il pannello non permette di spegnere una singola stanza via Modbus, quindi `Spento` mette la stanza in manuale a 5 °C in riscaldamento o a 35 °C in raffrescamento. Riaccendendola torna l'ultima temperatura manuale, oppure 20 °C o 25 °C se non è nota.
- Quando cambia la stagione, le stanze spente restano spente: la temperatura passa da 5 °C a 35 °C, o il contrario. Funziona se la stagione cambia da Home Assistant, dal pannello o dall'app, anche mentre Home Assistant è spento.
- Se il pannello ignora una modifica, Home Assistant mostra un errore invece di far finta che sia andata a buon fine. Gli utenti lo hanno segnalato per lo spegnimento di zona e per il boost aria dopo l'aggiornamento 2024 dell'app.
- Se una zona non risponde all'indirizzo previsto, in Impostazioni → Riparazioni compare un avviso che chiede di mandare i dati diagnostici. Il manuale dà due formule diverse per gli indirizzi dalla zona 5 in poi.
- Se una zona, un modulo o una stanza non risponde, diventa non disponibile solo quella. Prima si bloccava l'intera integrazione.
- I dispositivi di stanze o zone che il pannello non ha più si possono eliminare da Home Assistant.
- Se il pannello manda una risposta Modbus incompleta, l'integrazione riapre la connessione e ripete la richiesta. Prima la connessione poteva restare sfasata.

### Entità nuove

- Errore comunicazione sensori, uno per modulo, con l'elenco dei sensori che non rispondono.
- Ingresso temperatura esterna, disattivato di default: passa al pannello una temperatura esterna presa da Home Assistant.
- Pulsante Riscopri zone e stanze: ricarica l'integrazione dopo aver aggiunto stanze o moduli.
- Umidità alta, raffrescamento bloccato, per ogni stanza con sensore di umidità: spiega perché d'estate una stanza non raffresca.
- Modalità stanza, per ogni stanza: la modalità attiva sul pannello, comprese Party, Early bird, Buonanotte e Manuale temporaneo, che si impostano solo dal pannello o dall'app. Prima era solo un attributo del termostato.
- Tipo modulo, diagnostico: dice se il modulo ha la valvola miscelatrice.
- Icone per modalità zona, stagione, boost aria e sensori di mandata e rugiada.

### Configurazione

- Il campo Porta spiega cosa controllare se 502 non funziona: sul forum c'è un pannello configurato sulla 599.

### Protocollo

- L'integrazione segue la Rev.06 del manuale Eurotherm *SmartComfort 365 Modbus interface for home automation* (29/08/2023), condivisa nella [discussione del forum inDomus](https://github.com/indomus/forum/discussions/1439). La 0.1.1 era scritta sulla Rev.05 (21/02/2022).
- Confrontando le due revisioni, tutti i registri usati hanno lo stesso indirizzo e lo stesso significato. La Rev.06 aggiunge una tabella per ogni zona e per ogni modulo, dove la Rev.05 dava solo la regola dell'offset.
- Quelle tabelle, dalla zona 4 alla 8, non rispettano l'offset di 130 (480, 510, 640, 770, 900 invece di 490, 620, 750, 880, 1010). L'integrazione continua a usare l'offset e all'avvio controlla il registro Zone ID di ogni zona: se non coincide, scrive un avviso nel log. Serve un impianto con almeno 4 zone per sapere quale dei due è giusto.

### Per sviluppatori

- Il codice usa solo le API di Home Assistant 2026.11: proprietà `native_*` del termostato e `via_device_id` per collegare i dispositivi. Le vecchie verranno rimosse in 2027.8 e 2027.11.
- I test usano il pacchetto ufficiale `pytest-homeassistant`, che ha sostituito `pytest-homeassistant-custom-component`. La CI li esegue con Python 3.14 sulla versione minima (2026.11.0) e sull'ultima.
- I test falliscono se Home Assistant segnala che l'integrazione usa un'API deprecata: HA lo scrive solo nel log, quindi prima passavano lo stesso. La CI pubblica il riepilogo di pytest e la versione di HA come annotazione.
- I dati diagnostici scaricabili da Home Assistant contengono tutti i registri del pannello, comprese le tabelle zona della Rev.06. Salvando la parte `registers` in `tests/fixtures/real_panel.json`, i test girano sui dati di un pannello vero.

## 0.1.1

Versione originale di [pls70](https://github.com/pls70/ha-eurotherm-smart365).
