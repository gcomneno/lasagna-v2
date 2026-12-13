# LASAGNA V3 — Balance Edition

## Stato e autorità

Contratto architetturale canonico V3-M001-B per il Lasagna Balance Engine
(LBE). Il proprietario ha approvato **Strategy–Mediator con ottimizzazione
vincolata configurabile**. Questo documento formalizza tale decisione; non
riapre la scelta architetturale. Il [ROADMAP](ROADMAP.md) definisce dipendenze,
prototipo, criteri di accettazione e arresto.

M001 è esclusivamente documentale. I requisiti futuri non sono risultati
sperimentali, autorizzazioni a eseguire esperimenti o nuove API pubbliche.
Non si dichiarano novità scientifica, superiorità commerciale, prestazioni V3
dimostrate o ottimalità globale.

La baseline verificata localmente è il repository `gcomneno/lasagna-v2`, package
`lasagna-v2` 0.3.0, HEAD `0faea9c424cff9ca74cbca0f7d96b4027f973be2`.
Il working tree iniziale era pulito. Nessun `AGENTS.md` è stato trovato negli
antenati o nel repository. Si applicano [CONTRIBUTING](../../CONTRIBUTING.md),
[contratto API](../public-api-contract.md), [policy versioni](../release-versioning-policy.md)
e [ambito di manutenzione](../../README.md). La missione autorizza questi due
documenti V3; non modifica lo stato produttivo V2 o la sospensione degli
esperimenti stabilita dalla documentazione corrente.

## Ingredienti e responsabilità

Gli ingredienti sono quattro strategie sostituibili entro capacità e vincoli
espliciti. La sostituibilità non significa che ogni combinazione sia valida.

| Ruolo | Responsabilità | Risultato e dipendenze esplicite |
| --- | --- | --- |
| S — `SegmentationStrategy` | Proporre intervalli e confini ammissibili | Partizione ordinata, completa, senza sovrapposizioni; limiti di lunghezza e numero |
| P — `PredictionStrategy` | Stimare il modello e definire le predizioni | Famiglia, parametri, precisione rappresentabile, seed e stato/reset necessari |
| Q — `QuantizationStrategy` | Quantizzare i residui con politica e passo espliciti | Passo effettivo, residui interi, regola di arrotondamento e ricostruzione |
| C — `CodingStrategy` | Codificare reversibilmente i residui quantizzati | Payload, framing, modello/stato e reset, capacità del formato |
| Balance Engine — Mediator | Coordinare S/P/Q/C e il ciclo proposta/valutazione | Piano esplicito, esito verificato e traccia delle decisioni |
| Policy | Risolvere configurazione, default, capacità e precedenze | Configurazione immutabile e riproducibile, oppure errore esplicito |
| Specification | Validare i vincoli rigidi | Ammissibilità con motivi di rifiuto; nessuna modifica delle soglie |
| Adapter V2 | Riutilizzare ingredienti e layout esistenti | Conversione esplicita, senza alterare encoder/decoder produttivi |
| Contabilità | Calcolare e riconciliare il costo completo | Componenti di costo, totale esatto e dipendenze globali |
| Ottimizzatore vincolato | Esplorare candidati entro budget | Miglior piano ammissibile trovato, contatori e motivo di arresto |
| Verificatore finale | Controllare artefatto serializzato e decodificato | Fedeltà, metadati, autonomia del decoder, compatibilità e byte effettivi |

Questi sono confini di responsabilità, non l'obbligo di introdurre una classe,
un framework o una gerarchia per ogni riga. Funzioni e record semplici sono
sufficienti quando mantengono tali confini. Non introdurre ulteriori pattern
senza un bisogno concreto. Il Mediator non implementa internamente tutte le
strategie, non risolve la policy, non certifica i propri risultati e non diventa
una God Class.

```text
configurazione → Policy → Specification preliminare
                              ↓
                      LBE / Mediator ←→ ottimizzatore limitato
                              ↓
                         S → P → Q → C
                              ↓
                  piano + contabilità + ammissibilità
                              ↓ feedback sui costi e sui vincoli
                  Adapter / serializzazione esplicita
                              ↓
                 decoder autonomo → verifica finale
```

Il flusso ammette feedback tra ingredienti: cambiare S modifica il fitting P,
il comportamento Q, il framing C e i metadati; cambiare Q può favorire un altro
C; cambiare codec globale può cambiare la convenienza di più intervalli.
Il feedback trasporta misure e dipendenze, non percentuali di importanza.

## Configurazione utente

La Policy mantiene separate le categorie seguenti e registra sia i valori
richiesti sia quelli effettivamente risolti.

| Categoria | Semantica |
| --- | --- |
| Fedeltà rigida | Limiti obbligatori sulla ricostruzione finale, con metrica, dominio, unità e scope espliciti |
| Dimensione rigida opzionale | Massimo di byte completi; impossibilità dichiarata se nessun piano lo rispetta |
| Risorse rigide opzionali | Tempo, memoria, thread e limiti di lavoro; includono i tetti obbligatori del protocollo applicabile |
| Obiettivo primario | Minimo numero di byte dell'artefatto completo fra candidati ammissibili |
| Obiettivi secondari | Ordine lessicografico dichiarato, per esempio costo di decodifica o numero di segmenti, soltanto dopo la parità del costo primario |
| Strategie permesse | Allowlist e capacità: ciò che può essere proposto |
| Preferenze di strategia | Ordine di esplorazione o spareggio fra candidati altrimenti equivalenti; non derogano ai vincoli o al costo primario |
| Sforzo deterministico | Ordine candidati, numero di passate, valutazioni e serializzazioni, cap della frontiera e arresto |

Non sono ammesse percentuali arbitrarie per pesare S/P/Q/C. Non sommare errore,
byte e preferenze in uno score che consenta di comprare una violazione di
fedeltà. Una preferenza che esclude alternative deve essere espressa come
restrizione delle strategie permesse, non come peso nascosto.

I controlli avanzati comprendono confini obbligatori/proibiti e intervalli di
lunghezza S; famiglie P e regole di stato/seed/reset; passi Q espliciti, politiche
di quantizzazione e arrotondamento; codec C e scope dei reset; limiti di
coordinamento, frontiera e ricerca. Una richiesta incompatibile con il formato
o con un vincolo rigido è rifiutata, senza fallback silenzioso.

## Piani, stato e ricerca vincolata

Il piano contiene partizione, parametri predittivi rappresentabili, passi Q
effettivi, codec, reset, metadati e dipendenze necessarie alla ricostruzione.
Non richiede la serializzazione della storia della ricerca: tale storia è
evidenza sperimentale, mentre qualsiasi informazione necessaria al decoder
fa parte dei byte completi.

Ogni strategia dichiara il proprio stato e lo scope: campione, segmento, blocco
o stream. Sono vietati stato globale occulto, dipendenze dall'input originale
nel decoder e dipendenze da configurazioni esterne non incluse nell'artefatto.
Il decoder riceve solo artefatto e implementazione compatibile; non usa piano
esterno, corpus, log, cache dell'encoder o frontiera di ricerca.

L'ottimizzatore parte da un incumbent ammissibile verificato, propone modifiche
in ordine congelato, invalida le dipendenze interessate, richiede rivalutazione
di fedeltà e costo e conserva la migliore soluzione ammissibile trovata.
La mancanza di un incumbent ammissibile è un esito esplicito, mai una ragione
per allargare le soglie. Budget esaurito significa arresto; un risultato privo
delle prove obbligatorie non può essere promosso a successo.

Una valutazione locale non implica una serializzazione completa. Può usare
un calcolo esatto del costo o un limite sicuro per potare candidati; una stima
euristica non certifica il vincitore. Il costo di un codec globale richiede
rivalutazione di tutti i payload interessati. La politica esatta della frontiera,
i tie-break e gli operatori di modifica devono essere congelati prima di M003.
Il limite alla ricerca preclude qualsiasi pretesa di ottimo globale.

## Contabilità e verifica

Il costo include header, contesto, tabella segmenti, parametri attivi e inattivi
realmente serializzati, seed, passi, dizionari/modelli, reset, framing residui,
payload, checksum, padding, trailer e ogni side information necessaria.
Non si confrontano soli residui o soli payload. I log di audit estranei alla
decodifica sono misurati come risorsa, non nascosti dentro il costo del codec.
Se si introduce un container necessario, esso conta per intero per tutti i
confronti pertinenti.

Per il V2 nativo esistente, con `K` segmenti e contesto di `J` byte:

```text
B_V2 = 28 + J + 32*K + 16 + 12*K + somma(payload_segmento)
     = 44 + J + 44*K + somma(payload_segmento)
```

Il termine globale 44 e il costo di 44 byte per segmento sono distinti.
Il valore storico per segmento è 32 byte di record più 12 di header blocco;
non è tutto spreco eliminabile. Il contatore deve riconciliare intervalli
contigui dell'artefatto senza lacune o doppio conteggio, con totale uguale alla
lunghezza reale. La formula non sostituisce la verifica dei byte prodotti.

Ogni artefatto usato per una decisione sperimentale viene serializzato,
decodificato dal decoder esistente pertinente e verificato sul risultato finale.
La fedeltà è misurata contro l'input canonico dopo l'arrotondamento dei parametri
wire e la ricostruzione reale; `Q/2` teorico o MSE del fitting non certificano
un limite di errore massimo. Candidati non finiti o non rappresentabili vengono
rifiutati. Registrare errori, byte, hash, scelte, contatori e ragioni di rifiuto.

## Invarianti inderogabili

1. Nessuna preferenza, ottimizzazione o limite di risorse supera la fedeltà rigida.
2. Conta l'artefatto completo, con contabilizzazione esatta.
3. La verifica finale segue serializzazione e decodifica effettive.
4. Il decoder è autonomo; ogni dipendenza necessaria è esplicita e trasportata.
5. Ricerca e stato sono limitati e deterministici secondo un protocollo congelato.
6. API, comportamento e semantiche di decodifica V1/V2 restano preservati.
7. Nessun risultato locale o su microcorpus dimostra ottimalità globale.

## Confine del primo prototipo

M002/M003 useranno un assembler sperimentale V2 a piano esplicito, separato
dall'encoder produttivo. Ingredienti adatti da adattare sono in
[`lasagna2/core.py`](../../lasagna2/core.py): fitting/statistiche, predizione mean
e linear, quantizzazione uniforme a passo esplicito, codec raw int32, ZigZag
varint e zero-run varint, contesto e strutture V2. I simboli interni rimangono
interni: l'Adapter non promette stabilità pubblica di tali funzioni.

Il piano può variare P e Q per segmento e S entro i limiti preregistrati.
Per ogni stream V2 esiste **un solo codec residuo globale**; i blocchi e le run
mantengono i reset segmentali previsti dal decoder. Non si aggiungono codec
per-segmento o nuove semantiche wire. Random walk è escluso dal primo prototipo:
il V2 storico predice usando il campione originale precedente in encoding;
non lo si trasforma surrettiziamente in un predittore closed-loop. Le semantiche
storiche, compresa la decodifica V1, restano intatte.

I parametri V2 sono binary32; l'assembler deve ottenere residui coerenti con i
parametri effettivamente serializzati. Runtime numerico, fitting, ordine delle
operazioni, arrotondamenti e tie-break richiedono freeze prima di M003.
Non si modifica `encode_timeseries_v2` per accettare il piano sperimentale.

Il nome progetto V3 non assegna una versione wire. Il valore wire **3 è già
occupato** da `FORMAT_VERSION_EXPERIMENTAL_COMPACT` in
[`experimental_compact.py`](../../lasagna2/experimental_compact.py).
M001 non assegna nuovi identificatori e non promuove quel formato al supporto
pubblico. M004 conserva V2 oppure motiva e qualifica una nuova rappresentazione
senza reinterpretare versioni già utilizzate.

## Evidenza locale e provenienza

Le fonti seguenti sono state lette senza rieseguire esperimenti. I collegamenti
`.lab` identificano evidenza locale ignorata da Git: possono non essere presenti
in un clone. Questo documento non la incorpora, non la modifica e non sostituisce
un audit completo dei manifest storici.

| Evidenza | Fonte locale | Conclusione da preservare |
| --- | --- | --- |
| EXP-001 | [rapporto](../../.lab/EXP-001/run-20261205-001/REPORT.md) | Confronto esplorativo: V1 66735 B, V2 46991 B; nessuna generalizzazione competitiva |
| EXP-002 | [rapporto](../../.lab/EXP-002/run-20261205-001/REPORT.md) | 204 configurazioni; gate competitivo, vantaggio materiale, stabilità temporale e segnale commerciale FAIL |
| EXP-003 | [rapporto](../../.lab/EXP-003/run-001/REPORT.md) | RETHINK: soli record/backend non dimostrano competitività sulla serie osservata |
| EXP-004 | [rapporto](../../.lab/EXP-004/run-001/REPORT.md) | Esperimento valido, `CANDIDATE_GATE=FAIL`; closed-loop predictive quantization non supera il criterio competitivo congelato |
| EXP-005-R1, completamento via recovery-002 | [risultati finali](../../.lab/EXP-005/recovery-002/execution/results.json) | 51/51 configurazioni, 102/102 repliche; `COMPETITIVE_GATE=FAIL`, `SEISMIC_OPPORTUNITY_GATE=FAIL` |
| Anatomia strutturale V2 | [studio tracciato](../segment-byte-anatomy-study.md), EXP-003 | Costo fisso storico 44 B/segmento, distinto dal payload e dai costi globali |

Nel riepilogo finale EXP-005-R1: migliore Lasagna eleggibile **20186914 byte
completi**; STEIM2 **8540531 byte completi**; target competitivo storico
**7686477 byte** (`floor(8540531 * 9/10)`). Questi valori appartengono al confronto
storico e al suo container, non al nuovo microcorpus né a un risultato V3.

La catena di provenienza include [preparazione R1](../../.lab/EXP-005/run-002-r1/REPORT.md),
[recovery-002](../../.lab/EXP-005/recovery-002/REPORT.md) e i risultati finali sopra:
i primi rapporti descrivono blocchi/preparazione, non il completamento successivo.
Il JSON finale conserva tentativi falliti e riferimenti ai risultati importati;
`uninterrupted_timing_comparability=false`. EXP005A originale resta FAIL e il
guard/B originale resta bloccato; il completamento R1 non riscrive quegli esiti.

Non è stato trovato un record probatorio **ABA-001** nelle fonti locali consultate.
Non viene creato, attribuito o usato per sostenere l'architettura. L'approvazione
architetturale deriva dalla missione del proprietario, senza un verbale separato
versionato fornito nel repository. Formule esatte del microcorpus e altre scelte
aperte non sono ancora provenienza sperimentale: vanno congelate come specificato
nel [ROADMAP](ROADMAP.md) prima di qualsiasi esecuzione M003.
