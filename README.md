# L’Indice — le bonheur mondial, en clair

Agent conversationnel de visualisation de données consacré au Rapport mondial sur le bonheur 2019–2025.
Vous posez une question en français ; l’agent interroge les données avec un outil structuré, écrit du code
Plotly Python, l’exécute dans un processus isolé, affiche un graphique interactif et l’explique en français.
Les questions de suivi (« et en 2020 ? », « seulement l’Europe ») restent dans le même contexte.

![Aperçu de L’Indice](docs/apercu.png)

## Ce que fait l’agent

1. **`get_data`** — seul moyen d’accéder aux données. Requête structurée (filtres, colonnes, tri, limite, ou
   regroupement + agrégats) qui matérialise un extrait CSV sous un `dataset_id` et renvoie aperçu, statistiques
   et avertissements (troncature, années manquantes…). Le code de graphique ne lit jamais le fichier source.
2. **`render_chart`** — exécute le code Plotly écrit par le modèle sur le DataFrame `df` chargé depuis le
   `dataset_id`. Le code tourne dans un **worker Python séparé** (validation AST, builtins restreints,
   environnement minimal, délai maximal, dossier temporaire). En cas d’erreur, le message est renvoyé au modèle
   pour qu’il corrige son code.
3. **`present_answer`** — termine le tour : affiche le graphique validé (titre + explication markdown en
   français). Le graphique doit avoir été créé dans le tour courant.

Le flux est transmis au navigateur en **Server-Sent Events** (`session`, `status`, `chart`, `final`, `error`,
`done`) : l’utilisateur voit en direct « Consultation des données », « Création du graphique », etc.
Pendant les appels au modèle, qui peuvent rester silencieux plus de 30 s, le backend envoie toutes les 10 s un
commentaire SSE `: ping` ignoré par l’interface ; il empêche le proxy Next.js (délai d’inactivité de 30 s par
défaut) de couper la connexion en plein tour.

## Architecture

```
frontend/  Next.js 16 (App Router) + React 19 + TypeScript + CSS maison + Plotly.js 4.1.1
   │  POST /api/chat (SSE) via le proxy Next.js (/api/* → backend)
   ▼
backend/   FastAPI + agent Python (SDK OpenAI, boucle d’outils maison)
   ├── app/data.py, queries.py        lecture du CSV, résolution des pays/régions, requêtes structurées
   ├── app/tools.py, prompts.py       schémas des outils, prompt système français, runtime par tour
   ├── app/executor.py                lance le worker en sous-processus
   │      └── app/executor_worker.py  sandbox, thème Plotly « lindice », validation de la figure
   ├── app/store.py                   SQLite : sessions, messages, graphiques, mémoire
   └── app/main.py                    API HTTP + SSE
scripts/fake_openai_server.py         faux serveur compatible OpenAI pour tester sans clé
bonheur-mondial-2019-2025_clean.csv   jeu de données source (1 015 lignes, 15 colonnes)
```

- **Frontend** : identité éditoriale « L’Indice » (vert forêt, papier sauge, jaune soleil), accueil avec
  palmarès 2025 et questions d’exemple, conversation en streaming avec étapes en direct, carte graphique
  Plotly interactive (export PNG, bascule code Python, téléchargement CSV), erreur avec bouton « Réessayer »,
  interface mobile. La session est mémorisée dans `localStorage` et restaurée depuis SQLite au rechargement.
- **Mémoire** : chaque tour renvoie au modèle les derniers messages (12 par défaut). Les réponses assistant
  contenant un graphique sont enrichies d’un bloc interne (titre, `dataset_id`, code Plotly) pour que les
  questions de suivi soient comprises, sans jamais l’afficher dans l’interface.
- **Compatibilité Plotly** : Python `plotly` 7.x sérialise les tableaux en `{dtype, bdata}` ; le frontend
  épingle `plotly.js-dist-min@4.1.1`, la version correspondante.
- **Persistance** : `backend/artifacts/app.sqlite3` (sessions, messages, figures) et
  `backend/artifacts/datasets/ds_*.csv` (extraits téléchargeables). Les CSV sont conservés entre deux
  redémarrages, ce qui permet de rejouer les téléchargements d’une conversation restaurée.

## Démarrage rapide

Prérequis : **Python 3.11+** (testé avec 3.12), **Node.js 20+** (testé avec 26) et npm.

### 1. Backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1        # macOS / Linux : source .venv/bin/activate
pip install -r requirements.txt
Copy-Item .env.example .env       # puis renseignez OPENAI_API_KEY dans backend/.env
uvicorn app.main:app --reload --port 8000
```

Sous PowerShell, si `npm` est bloqué par la politique d’exécution (`npm.ps1`), utilisez `npm.cmd` ou
`cmd /c "npm.cmd …"`. Pour un affichage console sans accents cassés sous Windows, définissez
`$env:PYTHONUTF8="1"` avant de lancer `uvicorn`.

Vérification : <http://127.0.0.1:8000/api/health> renvoie `{"status":"ok","model_configured":true,…}`.

### 2. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Ouvrez <http://localhost:3000>. Le proxy Next.js redirige `/api/*` vers `http://127.0.0.1:8000` par défaut
(`BACKEND_URL` pour changer). Le backend autorise déjà `http://localhost:3000` et `http://127.0.0.1:3000`
dans `CORS_ORIGINS`.

### 3. Production

```powershell
cd frontend
$env:BACKEND_URL="https://api.example.com"   # figé dans le build : à définir avant npm run build
npm run build
npm run start                                 # port 3000
```

Le backend se lance avec `uvicorn app.main:app --host 0.0.0.0 --port 8000` (derrière un reverse proxy HTTPS).
Derrière Nginx, laisser passer le streaming SSE sans mise en tampon (le backend envoie déjà
`X-Accel-Buffering: no` et `Cache-Control: no-cache, no-transform`).

## Configuration

### Backend (`backend/.env` ou variables d’environnement)

| Variable | Défaut | Rôle |
|---|---|---|
| `OPENAI_API_KEY` | *(vide)* | Clé du fournisseur. Sans clé, l’interface démarre mais l’agent répond qu’il n’est pas configuré. |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | Point d’accès compatible OpenAI (`/chat/completions` avec `tools`). |
| `OPENAI_MODEL` | `gpt-4o-mini` | Modèle à utiliser. Il doit savoir appeler des fonctions. |
| `LLM_TEMPERATURE` | `0.2` | Température ; si le fournisseur la refuse, l’appel est retenté sans elle. |
| `LLM_TIMEOUT_SECONDS` | `90` | Délai maximal par appel modèle. |
| `LLM_MAX_STEPS` | `10` | Nombre maximal d’allers-retours modèle/outils par tour. |
| `DATA_PATH` | `../bonheur-mondial-2019-2025_clean.csv` | Chemin du CSV source. |
| `ARTIFACTS_DIR` | `backend/artifacts` | Dossier SQLite + CSV des datasets. |
| `DATABASE_PATH` | `<ARTIFACTS_DIR>/app.sqlite3` | Base SQLite. |
| `MAX_HISTORY_MESSAGES` | `12` | Messages précédents renvoyés au modèle (mémoire de conversation). |
| `CHART_TIMEOUT_SECONDS` | `20` | Délai maximal d’exécution du code de graphique. |
| `SSE_HEARTBEAT_SECONDS` | `10` | Intervalle des commentaires SSE `: ping` envoyés pendant l’attente du modèle (`0` pour désactiver). À garder bien inférieur au délai d’inactivité du proxy (30 s par défaut avec Next.js). |
| `CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Origines autorisées pour les appels navigateur directs. |

L’application fonctionne avec tout fournisseur exposant une API compatible OpenAI avec *function calling* :
OpenAI, OpenRouter, Groq, un serveur vLLM/Ollama compatible, etc. Il suffit d’ajuster `OPENAI_BASE_URL`,
`OPENAI_API_KEY` et `OPENAI_MODEL`. Les modèles de raisonnement qui renvoient un champ `reasoning_content`
sont gérés (le champ est renvoyé tel quel pendant la boucle d’outils).

### Frontend (`frontend/.env.local` ou variables d’environnement)

| Variable | Défaut | Rôle |
|---|---|---|
| `BACKEND_URL` | `http://127.0.0.1:8000` | Cible du proxy Next.js. **Figée au build** en production. |
| `NEXT_PUBLIC_API_BASE` | *(vide)* | Si renseignée, le navigateur appelle directement cette URL au lieu du proxy (penser à `CORS_ORIGINS`). |

## Tester sans clé API (mode développement)

`scripts/fake_openai_server.py` simule un modèle compatible OpenAI qui choisit un jeu de requêtes et de
graphiques prédéfinis selon la question (classement, régions, évolution, décomposition). Il sert uniquement à
tester la boucle complète, le streaming et l’interface sans rien payer ; il ne comprend que quelques tournures.

```powershell
# Terminal 1 — faux modèle
python scripts/fake_openai_server.py                    # http://127.0.0.1:4010/v1

# Terminal 2 — backend branché sur le faux modèle
cd backend
$env:OPENAI_BASE_URL="http://127.0.0.1:4010/v1"; $env:OPENAI_API_KEY="fake"; $env:OPENAI_MODEL="fake-model"
python -m uvicorn app.main:app --port 8000

# Terminal 3 — frontend
cd frontend
cmd /c "npm.cmd run dev"
```

Pour simuler un modèle lent (et vérifier que la connexion survit aux silences de plus de 30 s à travers le proxy
Next.js) : `$env:FAKE_LLM_DELAY_SECONDS="35"; python scripts/fake_openai_server.py` — chaque appel à partir du
deuxième attend 35 s, les commentaires `: ping` maintiennent le flux, puis la réponse arrive normalement.

Scénarios vérifiés de bout en bout avec ce dispositif : classement 2025, question de suivi « Et en 2020 ? »
(même session, graphique et explication mis à jour), rechargement de page (conversation restaurée depuis
SQLite), panne du fournisseur (une seule carte d’erreur, puis « Réessayer »), modèle lent (35 s de silence par
appel), affichage mobile 390 px.

## Explorateur de données

La page <http://localhost:3000/explorer> présente dix graphiques interactifs (classement, distribution,
évolution, PIB et score, deux composantes au choix, profil des régions, corrélations, écarts, trajectoires,
intervalles de confiance) avec des filtres communs : période, pays et régions. Elle fonctionne sans clé API.

Sous chaque graphique de l’agent, « Explorer ces données » affiche les lignes utilisées, les filtre et permet de
rejouer le graphique. Seuls les filtres présents dans ses données sont proposés (année, région, pays). Si le
code d’origine attend davantage de lignes que la sélection, un message invite à élargir le filtre.

## API HTTP

| Méthode | Route | Description |
|---|---|---|
| `GET` | `/api/health` | État du service, configuration du modèle, taille du jeu de données. |
| `GET` | `/api/overview` | Chiffres clés, top 5 de la dernière année, questions d’exemple, modèle configuré. |
| `POST` | `/api/chat` | Corps `{ "session_id": string \| null, "message": string }`. Réponse `text/event-stream`. |
| `GET` | `/api/sessions/{id}` | Session complète : messages et graphiques associés (pour restaurer l’interface). |
| `GET` | `/api/charts/{id}` | Graphique seul (figure Plotly, code, dataset). |
| `GET` | `/api/datasets/{id}/csv` | Téléchargement de l’extrait de données utilisé par un graphique. |
| `GET` | `/api/explorer/data` | Jeu de données complet en format compact, pour l’explorateur. |
| `POST` | `/api/charts/{id}/filter` | Corps `{ "annees"?, "regions"?, "pays"? }`. Réexécute le code du graphique sur les lignes filtrées, sans rien enregistrer. |

Événements SSE de `/api/chat` :

- `session` : `{ session_id }` — émis dès qu’une session est créée ou reprise ;
- `status` : `{ id, stage, state, label }` — étapes (`running`, `done`, `error`) affichées en direct ;
- `chart` : `{ id, title, code, dataset_id, figure, csv_url }` — figure Plotly prête à afficher ;
- `final` : `{ message_id, content, chart_id }` — explication finale en markdown ;
- `error` : `{ message }` — message d’erreur en français (clé refusée, modèle introuvable, limite de débit,
  fournisseur injoignable, délai dépassé, modèle non configuré, échec après corrections…) ;
- `done` : fin du flux.

Des commentaires SSE `: ping` (lignes commençant par `:`, donc sans événement) sont intercalés toutes les
`SSE_HEARTBEAT_SECONDS` pendant les longues attentes ; les clients SSE les ignorent par construction.
Si le navigateur ferme la connexion avant la fin d’un tour (rechargement, « Nouvelle conversation », onglet
fermé, coupure réseau), le backend annule le tour et retire de l’historique la question restée sans réponse,
pour qu’une nouvelle tentative ne crée pas de doublon.

## Le jeu de données

`bonheur-mondial-2019-2025_clean.csv` : 1 015 lignes, 155 pays (code ISO-3), 10 régions, éditions 2019 à 2025,
aucune valeur manquante.

- `score` : score de bonheur (échelle de Cantril, ~0 à 8). `rang` : rang officiel de l’édition, conservé tel
  quel (il peut différer légèrement d’un tri recalculé sur `score`).
- `pib`, `soutien`, `sante`, `liberte`, `generosite`, `corruption`, `dystopia` sont des **contributions au
  score** en points, pas des indicateurs bruts ; leur somme vaut `score` à 0,003 près.
- Pour `corruption`, une contribution **plus élevée** signifie une corruption perçue **plus faible**.
- Le panneau est déséquilibré : 136 à 152 pays selon l’année, 135 pays présents sur les 7 années. Eswatini
  (ex-Swaziland, `SWZ`) n’a pas de ligne en 2022.
- Les noms de pays sont affichés en français ; les alias anglais d’origine (`Finland`, `Swaziland`…), les
  codes ISO-3 et quelques raccourcis (`USA`, `UK`, `RDC`…) sont acceptés par `get_data`.
- Exemple : en 2025, le top 5 est Finlande (7,764), Islande (7,540), Danemark (7,539), Costa Rica (7,439),
  Suède (7,255) ; la région à la moyenne la plus élevée est l’Océanie (6,9555), devant l’Europe de l’Ouest
  (6,8454).

Le modèle reçoit ces définitions et les règles de rédaction dans `backend/app/prompts.py` : réponse toujours en
français, chiffres uniquement issus des outils, titres d’axes et libellés en français, nuance de lecture
obligatoire (échelle, contributions, pays manquants, corrélation ≠ causalité).

## Tests

```powershell
# Backend : 33 tests (données, requêtes, explorateur, sandbox, store, agent, SSE, API) — aucun appel réseau
cd backend
python -m unittest discover -s tests -v

# Frontend : types + build de production
cd frontend
cmd /c "npm.cmd run typecheck"
cmd /c "npm.cmd run build"
```

La suite backend utilise un faux modèle scripté (`ScriptedLLM`) : elle vérifie le déroulement complet d’un
tour (SSE, création du graphique, titre final, statistiques imprimées transmises au modèle), la mémoire de
suivi (graphiques précédents rejoués comme appels d’outils), le refus de réafficher un graphique d’un tour
précédent, les erreurs modèle (un seul événement `error`), les commentaires de maintien de connexion SSE, la
suppression d’une question abandonnée lorsque le client se déconnecte pendant l’appel au modèle, ainsi que les
rejets de la sandbox (`import os`, `open`, `getattr`, attributs `__…__`, `to_csv`, `np.savetxt`, `fig.show()`,
délai dépassé).

## Sécurité et limites

Le worker de code est conçu pour un **usage local ou une démonstration de confiance**. Il combine plusieurs
barrières : sous-processus `python -I -X utf8`, validation AST (imports autorisés, appels et méthodes
sensibles interdits), builtins restreints, environnement réduit (aucune clé API), dossier de travail
temporaire, délai maximal, taille de figure limitée, refus des URL externes et des images intégrées. Ce n’est
**pas une frontière de sécurité étanche** face à du code Python arbitraire : la validation par liste noire
peut être contournée par un attaquant déterminé (par exemple via des gadgets de formatage), et le code
s’exécute avec les droits de l’utilisateur qui lance le backend.

Pour un déploiement public :

- exécutez le worker dans un conteneur dédié **sans réseau** (le backend, lui, doit joindre le fournisseur du
  modèle), avec utilisateur non privilégié, système de fichiers en lecture seule, limites CPU/mémoire/pids et
  politique seccomp ; ou isolez-le sur une machine distincte ;
- ajoutez une authentification et une limitation de débit sur `/api/chat` : toute personne qui possède un
  identifiant de session peut lire la conversation correspondante, et chaque question consomme des jetons du
  modèle ;
- nettoyez périodiquement `backend/artifacts/` (sessions et CSV s’accumulent) ;
- servez l’ensemble en HTTPS derrière un reverse proxy et restreignez `CORS_ORIGINS` à votre domaine ;
- gardez `backend/.env` hors du dépôt et ne donnez jamais la clé du modèle au worker.

Le contenu des figures et des explications provient d’un modèle de langage : l’agent est conçu pour ne citer
que des chiffres calculés par les outils, mais les réponses restent à relire dans un cadre critique.

## Dépannage

| Symptôme | Piste |
|---|---|
| « Le modèle n’est pas configuré… » | `OPENAI_API_KEY` ou `OPENAI_MODEL` manquant dans `backend/.env` ; redémarrer le backend. |
| « La clé API du modèle a été refusée » | Vérifier `OPENAI_API_KEY` et `OPENAI_BASE_URL` (la clé doit correspondre au fournisseur). |
| « Impossible de joindre le point d’accès du modèle » | `OPENAI_BASE_URL` erroné, faux serveur arrêté ou pas d’accès réseau. |
| Le palmarès de l’accueil affiche « Le classement n’est pas disponible » | Backend non démarré ou `BACKEND_URL` incorrect ; bouton « Réessayer ». |
| Le classement s’affiche mais la question échoue avec « Impossible de joindre le serveur » | Vérifier `http://127.0.0.1:8000/api/health` et relancer le frontend. |
| Les étapes n’apparaissent plus en direct derrière un reverse proxy | Désactiver la mise en tampon (buffering) et la compression sur `/api/chat`. |
| `Flux SSE interrompu : client déconnecté (session=…, dernière étape=…, événements envoyés=…, écoulé=…, tour terminé=False)` dans les logs | Simple notice INFO, pas une erreur serveur : le navigateur a fermé la connexion avant la fin (rechargement, « Nouvelle conversation », onglet fermé, coupure réseau) et la question sans réponse est retirée de l’historique. Si la coupure tombe seule environ 30 s après la dernière étape avec un modèle lent, c’est le délai d’inactivité d’un proxy (30 s par défaut avec Next.js) : laisser `SSE_HEARTBEAT_SECONDS` actif et vérifier qu’aucun intermédiaire ne met en tampon `/api/chat`. |
| `La connexion au serveur a été interrompue avant la fin de la réponse…` dans l’interface | Le flux SSE a été coupé en cours de route (backend arrêté, proxy ou réseau). Vérifier que le backend tourne toujours, puis « Réessayer ». |
| `npm` ne se lance pas dans PowerShell | `cmd /c "npm.cmd run dev"` ou `npm.cmd run build`. |
| Le graphique est vide ou illisible | L’agent reçoit les avertissements de `render_chart` et corrige ; sinon reformuler la demande. |

## Structure du dépôt

```
backend/
  app/               code FastAPI et agent
  tests/             suite unittest
  requirements.txt
  .env.example
frontend/
  app/               layout, page, styles globaux, icône
  components/        Chat, Sidebar, Hero, MessageList, ChartCard, PlotlyChart, Composer, icônes,
                     Explorer, ExplorerFilters, ExplorerChart, ChartDataExplorer
  lib/               types partagés et client HTTP/SSE
  types/             déclaration de types pour plotly.js-dist-min
  next.config.ts     proxy /api/* vers BACKEND_URL
  .env.example
scripts/
  fake_openai_server.py
docs/
  apercu.png
bonheur-mondial-2019-2025_clean.csv
README.md
```
