# Atomic Splash Studio

Application web **locale** pour discuter avec Qwen4 via le serveur API d'Atomic Chat ou le serveur OpenAI-compatible de Splash. Optimisée pour macOS Apple Silicon, mais utilisable sous Windows/Linux avec Python 3.10+.

## Démarrer sur ton Mac

1. Ouvre un terminal dans le dossier du projet.
2. Ouvre Atomic Chat → **Serveur API local**, active-le et charge ton modèle Splash.
3. Dans Terminal :

```bash
chmod +x lancer.command
./lancer.command
```

4. Le navigateur par défaut ouvre **http://127.0.0.1:8765**. Dans l'onglet *Système* de l'inspecteur, renseigne l'URL de ton API Atomic Chat (normalement `http://127.0.0.1:1337/v1`) et une clé API si le moteur en exige une. Clique sur *Enregistrer la connexion*, puis sélectionne Qwen4 dans le menu supérieur.

Le lancement crée `.venv/` dans le dossier du projet et installe FastAPI, Uvicorn, httpx, Mistune, Bleach et keyring.

## Fonctionnalités

- **Chats persistants** (SQLite + WAL), multiples fils, renommage, recherche plein texte, épingles, archives et suppression avec confirmation.
- **Réponses en streaming**, réflexion séparée visible en direct et repliable, arrêt d'une génération.
- **Réglages** : température, Top P, Top K, Min P, pénalités, effort, budget de réflexion et tokens de sortie. Profils sauvegardables.
- **Markdown** : tableaux, listes, citations, cases à cocher, MathJax SVG local et coloration Prism locale pour Python, JS, TS, Bash, JSON, CSS, SQL, HTML.
- **Observabilité** : durée, TTFT, tokens API, vitesse, état d'arrêt, indicateurs exacts versus estimés.
- **Exports** Markdown/JSON, sauvegarde SQLite, import **en lecture seule** des résultats de l'ancien CLI `test_atomic_splash/resultats_splash/`.
- **Thème clair/sombre/auto**, interface mobile responsive, recherche `⌘ K`, nouvelle conversation `⌘ N`, envoi `Entrée`.
- **Pièces jointes** — six fichiers de 8 Mio maximum chacun, avec extraction de texte et option Vision pour les images. Voir le [guide des outils](docs/WEB_FILES_TOOLS.md).

## Emplacements

```text
Documents/LLM/
├── test_atomic_splash/                 # ancien CLI intact
└── atomic-splash-studio/
    ├── lancer.command
    ├── launch.py
    ├── app/                         # API backend locale
    ├── web/                         # interface et bibliothèques embarquées
    ├── prompts/                     # défi Python initial
    └── data/                        # historique et préférences (créé au premier lancement)
        ├── studio.sqlite3
        └── config.json              # sans clé API
```

**La clé API est sauvegardée dans le Trousseau macOS par `keyring`**, quand disponible. Elle n'est jamais sauvegardée dans la base, dans `config.json` ou transmise au navigateur après configuration. Si le trousseau est indisponible, la clé reste en mémoire pour la durée du serveur, ou peut être fournie via `ATOMIC_CHAT_API_KEY` dans l'environnement avant de démarrer. Les exportations ne contiennent pas le secret.

### Appeler l'API directe Splash

Dans l'onglet **Système**, mets l'URL `http://127.0.0.1:PORT/v1` du **véritable** processus Splash si elle est accessible. Ne présume pas que ce port est 8000 : identifie-le avec :

```bash
lsof -nP -iTCP -sTCP:LISTEN | grep -Ei 'python|splash|1337|8000'
```

Le proxy API d'Atomic Chat **peut ignorer les champs spécifiques à Splash**, comme `thinking_token_budget`. Le site envoie les champs, mais affiche les mesures réellement renvoyées. Si tu vois une réflexion excessive et une réponse vide, examine le motif d'arrêt et teste l'API directe.

## Sécurité

- Le serveur du site est lié à **127.0.0.1 uniquement**. Il n'est pas accessible depuis l'iPhone via le réseau local par défaut. Pour un iPhone, utiliser un accès privé sécurisé (Tailscale Serve avec une politique d'accès adaptée, ou tunnel SSH). Ne pas exposer ce serveur à Internet brut.
- Le navigateur ne parle qu'au serveur Python local. La clé `sk-atomic` n'apparaît ni dans le code JavaScript ni dans les exports.
- Requêtes de configuration d'URL limitées à `localhost` et `127.0.0.1` : pas de proxy arbitraire.
- Markdown du modèle échappé puis nettoyé par Bleach avant affichage. Les extraits de code ne sont **jamais exécutés** automatiquement.
- Les écritures provenant d'une origine externe sont refusées.
- Si une clé API a été divulguée, révoque-la et utilise-en une nouvelle.

## Performances

Pas de React, Next, bundler ou dépendances réseau dans le navigateur. JavaScript natif, styles CSS natifs, PrismJS et MathJax SVG embarqués (chargé seulement si nécessaire), messages par lots via `requestAnimationFrame`. SQLite en mode WAL et récupération d'une centaine de messages par page. Utilisation de `content-visibility:auto` pour les grands historiques. L’inférence reste locale. Si tu actives Web, les requêtes de recherche et de lecture quittent ta machine. Ce choix est mémorisé par le navigateur.

## Tester

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Le navigateur peut être testé sur `http://127.0.0.1:8765` depuis ton Mac. Les requêtes d'essai ne sont pas envoyées au moteur tant que tu ne cliques pas sur Envoyer.

## Limites assumées

- Cette version se destine à une seule personne, sur un Mac. Elle n'implémente pas une gestion de comptes ni de droits multi-utilisateurs.
- La réouverture d'un chat après une interruption charge le contenu sauvegardé, mais ne reprend pas une génération interrompue au milieu d'un flux.
- L'historique complet est conservé dans SQLite. Par prudence, au plus 60 messages récents sont transmis par requête ; les très longues conversations nécessiteraient un mécanisme de synthèse.
- Une réponse structurée complexe dépend du format de streaming renvoyé par ton serveur. Les réponses Chat Completions OpenAI (avec `delta.content` et `delta.reasoning_content`) sont prises en charge.
- Les tokens estimés à partir des caractères ne sont pas des nombres exacts. Le débit affiché peut provenir des mesures du moteur ou être calculé à partir des tokens reçus.

## Conception et références de design

Fichier `.design/DESIGN.md` : décisions de design appliquant `frontend-design` (Anthropic) et `web-design-guidelines` (Vercel). Palette propre à un atelier d'inférence, densité typographique pensée pour le code, interfaces clavier et mobile, pas de gradients décoratifs ni de fausses statistiques.

## Bibliothèques embarquées

Les notices et licences des copies locales de MathJax et Prism sont disponibles dans [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
