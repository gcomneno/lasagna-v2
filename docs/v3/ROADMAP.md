# LASAGNA V3 — Contratto dei milestone e del prototipo

## Stato e regole di avanzamento

Questo contratto accompagna l'[architettura canonica](ARCHITECTURE.md).
M001 formalizza Strategy–Mediator e ottimizzazione vincolata configurabile.
I gate seguenti sono criteri ingegneristici di accettazione, **non risultati
dimostrati**. Nessun esperimento V3 è stato eseguito da questa missione.
L'eventuale accettazione documentale M001 non implica GO sperimentale M003.

Ogni milestone richiede le proprie dipendenze soddisfatte e un'autorizzazione
operativa pertinente. Un NO-GO arresta l'avanzamento; nessuna modifica di soglie,
corpus, confronti o budget dopo l'osservazione dei risultati può trasformarlo in
GO. Un'eventuale nuova ipotesi richiede un protocollo distinto e non cancella
il fallimento precedente. Le evidenze EXP-001–EXP-005 e il negativo EXP-004
rimangono preservati, con limiti di provenienza descritti nell'architettura.

## V3-M001 — Architectural Contract

**Dipendenze:** approvazione del proprietario, identità del repository e working
tree inizialmente pulito, lettura delle istruzioni applicabili e delle fonti.

**Deliverable:** `docs/v3/ARCHITECTURE.md` e questo `docs/v3/ROADMAP.md`, sul branch
dedicato `docs/v3-balance-architecture`; separazione delle responsabilità,
invarianti, contratto del prototipo e registro delle decisioni aperte.

**Accettazione:** coerenza con l'approvazione, fonti locali identificate,
nessuna evidenza inventata o conclusione negativa reinterpretata; diff limitato
ai due documenti, nessuna variazione del comportamento V2. Verificare e riportare
separatamente i gate di preservazione V2, coerenza architetturale e missione.

**Stop:** contraddizioni non risolte, provenienza necessaria assente senza
dichiarazione, modifiche fuori scope o impossibilità di rispettare un prerequisito
operativo. La preparazione dei documenti non certifica il prerequisito branch.

**Stato operativo aggiornato (M001-E):** il branch dedicato
`docs/v3-balance-architecture` esiste; il requisito di branch è soddisfatto.
Durante la preparazione precedente Git ne aveva rifiutato la creazione perché
`.git` era di sola lettura: l'impedimento è storico e non costituisce più un
blocco corrente. Questo aggiornamento non certifica la chiusura complessiva
di M001, che richiede ancora l'accettazione di tutti i propri gate.
Nessun commit, push o PR è autorizzato da questa correzione documentale.

## V3-M002 — Modular Components

**Dipendenze:** M001 completato, incluso il requisito operativo di branch;
contratti pubblici V1/V2 preservati.

**Readiness tecnica:** lo scope M002 è definito e azionabile; il branch non è
più un impedimento. Restano valide la dipendenza dall'accettazione complessiva
di M001 e l'autorizzazione operativa pertinente prima dell'implementazione.

**Deliverable:** ingredienti S/P/Q/C minimali e sostituibili, Policy e
Specification separate, contabilità esatta, verificatore e Adapter V2;
assembler sperimentale V2 a piano esplicito fuori dall'encoder produttivo;
contratti di dati, capacità, stato/reset ed errori documentati.

**Accettazione:** mean/linear, passi uniformi espliciti e i tre codec V2
producono artefatti accettati dal decoder V2 esistente; stato e limiti
rappresentabili espliciti, contabilità riconciliata e verifica dopo il round-trip.
Controlli mirati di compatibilità V1/V2 e di rifiuto dei piani invalidi; nessun
cambiamento dell'API/CLI o degli output produttivi preesistenti. La sostituzione
di una strategia non richiede riscrivere il Mediator.

**Stop:** necessità di cambiare il decoder V2 per leggere il prototipo,
alterazione delle semantiche V1/V2, stato occulto, costo non riconciliabile,
God Class o astrazioni prive di necessità. Nessuna campagna M003 prima del freeze.

## V3-M003 — Balance Engine Prototype

**Dipendenze:** M002 accettato; tutte le decisioni aperte qui sotto risolte;
protocollo, corpus, runtime, implementazioni e ordine delle prove congelati con
hash prima del primo encoding sperimentale. Nessuna ricerca di fattibilità sul
corpus di valutazione prima del freeze.

**Deliverable:** implementazione del Mediator con ricerca limitata, protocollo
preregistrato, manifest degli input e delle configurazioni, due esecuzioni
indipendenti, artefatti completi, verifica autonoma, ledger dei byte e delle
risorse, decisioni controfattuali e ablation, verdetto GO/NO-GO per tutti i gate.

### Corpus, baseline e spazio uniforme

Sei segnali deterministici di **2048 campioni** ciascuno: tre controlli semplici
e tre segnali misti. Le formule, gli intervalli dei regimi, le ampiezze e ogni
eventuale seed sono aperti e devono essere congelati prima di M003. Non selezionare
segnali dopo aver osservato la compressione. Ogni segnale è valutato con limite
di errore massimo assoluto `epsilon = 0.25` e `epsilon = 1`: **12 casi**.
Input canonici, metadati identici, dominio e unità sono parte del freeze.

Per caso e per esecuzione, la griglia uniforme obbligatoria è:

| Controllo | Valori |
| --- | --- |
| Lunghezza statica S | 64, 256, N=2048 |
| P uniforme | mean, linear |
| Q uniforme richiesto | epsilon/2, epsilon, 2*epsilon |
| C globale | raw, varint, zero-run |

Sono `3*2*3*3 = 54` configurazioni, tutte rendicontate anche se non ammissibili.
Non sono 54 configurazioni per segmento. Lunghezza 64 produce 32 segmenti,
256 ne produce 8, N ne produce 1. Random walk è escluso.

Le **sei baseline pubbliche V2** per caso usano `encode_timeseries_v2` invariato:
prodotto di `predictor={mean, linear}` e
`residual_coding={raw, varint, zero-run}`, con `segment_mode=fixed`,
`segment_length=64`, `C_Q=0`, `Q_MIN=epsilon`; gli argomenti inattivi sono
esplicitati nel manifest (`min_segment_length=32`, `max_segment_length=128`,
`mse_threshold=0.5`). Gli stessi metadati canonici si applicano a tutti.
Questa scelta usa il floor pubblico per ottenere un passo esplicito e non
introduce una promessa di fedeltà nell'encoder V2 produttivo. L'ammissibilità
dipende sempre dalla ricostruzione verificata.

La migliore baseline eleggibile è quella con meno byte completi; spareggi
deterministici congelati. LBE è inizializzato con quell'artefatto verificato,
disponibile come fallback senza ricodificarlo. Le 54 uniformi sono controlli
separati, non sostituiscono le sei baseline pubbliche. Una configurazione
uniforme ammissibile può migliorare l'incumbent prima della ricerca locale;
la sua provenienza resta distinta. Nessuna baseline eleggibile in un caso
significa NO-GO, senza aggiungere baseline dopo il risultato.

### Ricerca, serializzazioni e risorse

Massimo **32 segmenti per piano**, **due passate di ricerca per esecuzione**.
Il conteggio delle passate comprende anche la ricerca dell'ablation: il freeze
deve ripartire le due passate complessive fra percorso completo e ablation,
con uguale sforzo di ricerca nei due percorsi confrontati. Le alternative
diagnostiche dirette non avviano passate aggiuntive.
Le modifiche locali e la loro enumerazione vanno congelate; possono coordinare
confini, P, passi Q permessi e codec globale, senza usare random walk o
introdurre un codec residuo diverso per segmento.

Il tetto di **4096 valutazioni locali per caso** comprende qui entrambe le
ripetizioni: massimo **2048 per esecuzione**. Questo sotto-budget conservativo
non amplia il limite della missione. Il contatore è incrementato per ogni
proposta esaminata, comprese proposte rifiutate, potate o soddisfatte da cache;
le 60 configurazioni obbligatorie hanno un contatore separato e consumano le
risorse globali. Le valutazioni delle varianti diagnostiche consumano anch'esse
il budget locale. I contatori e l'ordine devono essere identici nelle ripetizioni.
Il preregistro deve allocare sotto-budget per ricerca completa, ablation e
diagnostiche la cui somma non superi 2048; l'ablation non riceve un secondo
budget esterno a questo tetto.

Il tetto è di **128 artefatti completi per caso per esecuzione**, per ciascuna
delle **due esecuzioni indipendenti** dei **12 casi**. Per caso e per esecuzione,
**64 slot sono allocati obbligatoriamente** e **64 slot aggiuntivi sono
disponibili**, così ripartiti:

| Categoria | Slot per esecuzione e caso |
| --- | ---: |
| Griglia uniforme, inclusi i controlli | 54 |
| Baseline pubbliche V2 | 6 |
| Risultato coordinato finale | 1 |
| Alternativa con selezione MSE-only oppure payload-only | 1 |
| Controfattuale con una decisione rimossa/sostituita | 1 |
| Ablation del feedback responsabile | 1 |
| Subtotale obbligatorio allocato | 64 |
| Slot aggiuntivi disponibili, da allocare nel preregistro | 64 |
| Tetto totale | 128 |

Gli slot includono anche artefatti invalidi, tentativi e serializzazioni in
memoria, non soltanto file salvati o candidati unici. Duplicare un artefatto
esistente senza ricodifica non è una nuova serializzazione. Le categorie sono
riservate: non consumare slot diagnostici per ampliare la ricerca. Tutte le
baseline, alternative, controfattuali, ablation e tutti i tentativi di
serializzazione completa consumano il medesimo budget, inclusi quelli coperti
dagli slot aggiuntivi; non esistono quote esterne. L'allocazione degli slot
aggiuntivi va congelata prima del run. Al massimo
`12*2*128 = 3072` artefatti completi nell'intero protocollo. Le ripetizioni
non riusano risultati o cache della prima esecuzione.

La ricerca valuta piani senza assemblare stream completi, usando contabilità
esatta sul layout V2 e verifica numerica coerente con i parametri wire.
Codificare un payload locale per misurarne la lunghezza conta come lavoro,
ma non come artefatto completo; materializzare uno stream intero, anche
temporaneamente, consuma uno slot. Non sono ammesse serializzazioni nascoste
per scegliere fra migliaia di piani. Il vincitore finale e tutte le evidenze
diagnostiche devono passare serializzazione e verifica reale. Se non bastano
gli slot per dimostrare i gate, l'esito è NO-GO.

Limiti globali: **un thread numerico**, **256 MiB di memoria**, **600 secondi
totali** per l'intero protocollo, incluse entrambe le esecuzioni dei 12 casi.
I casi e le esecuzioni sono sequenziali, senza worker numerici paralleli.
Il tempo non determina l'ordine dei candidati: il lavoro è limitato dai
contatori; timeout o memoria esaurita causano NO-GO, non un risultato adattato.

Lo scope obbligatorio include generazione/canonicalizzazione del corpus,
import e avvio del runtime sperimentale, baseline, griglia, ricerca, varianti,
serializzazione, decoder, verifica, contabilità, hash, log e produzione del
riepilogo per entrambe le esecuzioni. Non si moltiplicano i 600 secondi per
caso o replica. Tempo umano di redazione/preregistrazione e lettura delle
evidenze precedenti sono esterni; non vi si sposta lavoro numerico del protocollo.

La memoria è il picco aggregato dei processi del protocollo, inclusi harness,
runtime, decoder, input, cache e buffer di verifica; non solo il payload o il
singolo worker. `RLIMIT_AS` non è una misura equivalente di RSS aggregato.
La metrica operativa esatta (per esempio contabilità del gruppo di processi),
lo strumento, l'inclusione della cache filesystem, il clock monotono, i confini
dei timer e la frequenza dei controlli restano da congelare. Non avviare M003
finché questo scope non è misurabile e imponibile. Misure mancanti non sono PASS.

### Prove decisionali e gate GO/NO-GO

Definire `B_i` come byte completi della migliore baseline pubblica eleggibile
del caso i e `L_i` come byte completi del risultato LBE verificato. Il risparmio
aggregato è `1 - somma(L_i)/somma(B_i)` sui 12 casi, usando una sola esecuzione
poiché l'altra deve essere byte-identica. Non usare la media delle percentuali.

GO richiede **tutti** i criteri seguenti:

1. Tutti i 12 casi hanno almeno una baseline eleggibile. Nessun artefatto dichiarato
   ammissibile o finale viola la fedeltà. I candidati fuori soglia sono marcati
   rifiutati, mai promossi o omessi dal ledger.
2. Contabilità esatta e compatibilità con il decoder V2 esistente; decoder autonomo,
   campioni e metadati finali verificati, senza cambio delle semantiche V1/V2.
3. Due esecuzioni indipendenti danno gli stessi byte, scelte, ordinamento e
   contatori deterministici. Tempi e picchi di memoria sono misurati separatamente
   e non devono essere identici, ma devono rispettare i limiti.
4. Nessuna regressione per caso: `L_i <= B_i` per ogni i.
5. Riduzione aggregata dei byte completi almeno **5%**.
6. Almeno **due degli stessi tre segnali misti** migliorano di almeno **5% a
   entrambe** le soglie di fedeltà rispetto alle rispettive baseline.
7. Almeno **due decisioni controfattuali verificate su intervalli distinti**
   dimostrano beneficio netto: alternativa ammissibile con la decisione rimossa
   o sostituita, tutto il resto fissato secondo protocollo, e costo completo
   strettamente maggiore. Registrare caso, intervallo, modifica, dipendenze,
   byte di tutte le componenti, fedeltà e delta. Un'alternativa non ammissibile
   non dimostra un vantaggio di costo. I due intervalli possono appartenere a
   casi diversi; una sola coppia non viene contata due volte nelle ripetizioni.
8. Almeno una decisione verificata mostra che una selezione **MSE-only oppure
   payload-only** sceglie un'alternativa ammissibile con costo completo maggiore.
   Dichiarare regola e spareggi prima del run; includere framing e costo del
   cambio di segmentazione/codec. Un semplice confronto di stime non basta.
9. L'ablation del feedback responsabile elimina una parte **strettamente positiva**
   del risparmio: definire prima il feedback disabilitato e mantenere corpus,
   vincoli, budget, ordine e altre scelte di controllo congelati. Misurare
   `L_ablation - L_full > 0` sui casi preregistrati pertinenti e verificare
   l'ammissibilità di entrambi. La sola griglia uniforme non prova beneficio
   della mediazione; attribuire separatamente i risparmi.
10. Tutti i limiti di segmenti, passate, valutazioni, serializzazioni, thread,
    memoria e tempo sono rispettati, includendo controlli e diagnostiche.

**Accettazione M003:** protocollo completo, prove verificabili e tutti i gate GO.
**Stop M003:** qualsiasi criterio fallito, prova obbligatoria mancante, limite
superato o freeze violato dà NO-GO. Arrestare l'avanzamento a M004; conservare
risultati e rifiuti. Non ritoccare corpus, epsilon, soglie, baseline, ablation
o budget dopo il risultato. Il microcorpus qualifica soltanto questa ipotesi
ingegneristica, non competitività o generalizzazione scientifica.

## V3-M004 — Binary Representation

**Dipendenze:** M003 GO e traccia verificata dei piani equivalenti.

**Deliverable:** decisione motivata di conservare V2 oppure proposta di nuova
rappresentazione, specifica di stato/framing/costi, decoder autonomo e piano
di compatibilità. Non presumere che il numero di progetto V3 sia un wire ID;
wire 3 è già occupato dal compact sperimentale. L'assegnazione eventuale è
successiva a M001 e richiede ricognizione degli identificatori e policy di rilascio.

**Accettazione:** conservare V2 è un esito valido se motivato. Per una nuova
rappresentazione: stessi piani S/P/Q/C, metadati e ricostruzioni equivalenti
verificate rispetto a V2, con regola di equivalenza numerica congelata prima
delle prove; almeno **5% di riduzione aggregata dei byte completi** contro
quei piani V2 equivalenti. Nessun vantaggio attribuito al wire ottenuto
cambiando fedeltà, segmentazione, Q o decoder di confronto. Preservare decode
V1/V2; qualificare robustezza e compatibilità separatamente.

**Stop:** nuova rappresentazione sotto soglia, equivalenza non dimostrata,
decoder dipendente da side information omessa, collisione di versione o cambio
incompatibile di V1/V2. Scartare la nuova rappresentazione; un eventuale percorso
che conserva V2 richiede una decisione esplicita documentata prima di M005.

## V3-M005 — Competitive Qualification

**Dipendenze:** M004 accettato con rappresentazione fissata; fedeltà, risorse,
ambito primario e concorrenti eleggibili definiti prima dell'esecuzione.

**Deliverable:** confronto competitivo preregistrato con corpus e scope primario
congelati, versioni e matrici concorrenti, criteri di eleggibilità comuni,
contabilità completa, ripetizioni e budget; report inclusivo di tutti gli esiti.

**Accettazione:** almeno **10% più piccolo del migliore concorrente eleggibile**
nel primario congelato: `B_LBE <= 0.90 * B_best_competitor`, con arrotondamento
intero conservativo. Definire nel preregistro unità di confronto e aggregazione
senza selezionarle a posteriori; pari vincoli di fedeltà e scope di metadati.
Nessuna esclusione opportunistica dei concorrenti più forti. Il target storico
EXP-005 di 7686477 B non è il target numerico universale di M005.

**Stop:** vantaggio sotto il 10%, confronto non comparabile, concorrente
obbligatorio mancante, limite superato o tuning successivo al freeze. Nessuna
qualificazione competitiva o avanzamento a M006 su un NO-GO.

## V3-M006 — Independent Dataset Validation

**Dipendenze:** M005 accettato; implementazione, configurazione, metriche,
soglie e procedura di selezione dei dati indipendenti congelate prima di accedervi.

**Deliverable:** validazione su dataset indipendenti mai usati per tuning o
selezione architetturale, con provenienza, manifest e report di conferma,
inclusi esiti negativi e limiti di trasferibilità.

**Accettazione:** conferma dei criteri di fedeltà, risorse e vantaggio competitivo
di M005 nel nuovo scope preregistrato, **senza tuning** di algoritmi, parametri,
soglie o selezione dei dataset dopo l'accesso. Dichiarare il dominio esatto
confermato, senza estenderlo oltre i dati e i criteri verificati.

**Stop:** mancata conferma, contaminazione da tuning o indipendenza non
dimostrata. Conservare il risultato negativo; non rivendicare generalizzazione,
readiness commerciale o successo globale del progetto.

## Decisioni aperte — freeze obbligatorio prima di M003

| Decisione | Contenuto da congelare | Evidenza richiesta |
| --- | --- | --- |
| Formule esatte del microcorpus | Tre controlli e tre misti, regimi, ampiezze, intervalli, semi se presenti, metadati | Formule versionate, buffer canonici/hash, ordine dei 12 casi |
| Runtime e regole numeriche | Versione runtime, fitting, ordine operazioni, binary32 V2, arrotondamento residui e spareggi | Identità ambiente e codice; esempi limite; nessuna tolleranza che allarghi epsilon |
| Misura risorse | Scope obbligatorio sopra, strumenti, metrica memoria/cache, timer, watchdog e arresto | Protocollo imponibile; nessuna equivalenza implicita fra address space e RSS |
| Frontiera e ricerca | Dominanza, cap, eviction, ordine e spareggi; confini/operatori ammessi; gestione cache | Enumerazione deterministica, contatori, dimostrazione statica dei tetti |
| Ablation e alternative | Feedback responsabile, casi/intervalli selezionati con regola deterministica, alternativa MSE-only o payload-only e tie-break | Definizioni preregistrate e allocazione degli slot diagnostici |

Le decisioni possono essere risolte in un protocollo successivo prima del run;
non sono risultati mancanti da inventare in M001. Se il freeze non permette
di costruire tutte le prove entro 128 slot per esecuzione e caso, preservando
i 64 slot obbligatori allocati e preregistrando l'uso dei 64 aggiuntivi
disponibili, fermarsi prima dell'esecuzione. Restano vincolanti il tetto globale
di 3072 artefatti, i 600 secondi totali per entrambe le esecuzioni e il limite
di memoria di 256 MiB. Il budget non viene ampliato per completare una dimostrazione
diventata conveniente dopo l'osservazione dei risultati.
