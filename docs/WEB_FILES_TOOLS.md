# Intégrations web, documents et appels d’outils — Atomic Splash Studio 1.1

## Architecture

```text
Navigateur (127.0.0.1:8765)
   ├─ Chat + paramètres + pièces jointes (FormData)
   └─ Événements NDJSON en flux
          ↓
Serveur FastAPI local (127.0.0.1:8765)
   ├─ SQLite: chats, messages, attachments, tool_events
   ├─ data/attachments/<UUID>.bin
   ├─ Extraction document: texte UTF-8 / pypdf / DOCX
   ├─ Recherche DDGS (sur option explicite Web)
   ├─ Fonctions sûres: calculator / current_datetime / read_attachment
   ├─ Lecture web HTTPS publique, sans redirection (option Web)
   └─ Agent loop: 12 tours et 12 appels maximum, puis 2 essais de synthèse au plus
          ↓
Atomic Chat, API locale OpenAI-compatible (127.0.0.1:1337/v1)
          ↓
Splash / Qwen4 (réflexion, réponse, tool_calls)
```

## Différences entre Atomic Chat et Splash Studio

- **Atomic Chat** possède son propre client MCP (STDIO, HTTP, SSE). Ses outils MCP configurés dans l’application ne sont **pas** exposés automatiquement par `/v1/chat/completions`.
- **Splash** accepte les paramètres `tools` et `tool_choice` des requêtes Chat Completions ; il renvoie des appels structurés, mais **n’exécute pas les outils**.
- **Studio** est ici le client d’outils : il interprète `delta.tool_calls`, exécute les fonctions autorisées, renvoie les messages `role: tool`, et demande une nouvelle complétion.
- Si ton modèle ou la passerelle ne gère pas les appels d’outils structurés, désactive **Outils**. La recherche préalable fonctionne toujours avec **Web**, indépendamment de `tool_calls`.

## Recherche web

Web est désactivé au premier lancement. Lorsque l’utilisateur l’active, le serveur lit directement le lien HTTPS fourni ou envoie une requête au fournisseur externe DDGS ; cinq résultats maximum sont injectés dans le contexte et affichés dans les traces. Si le modèle appelle à nouveau `web_search`, le backend recherche puis lui retourne les nouveaux résultats.

Cette recherche ne passe pas par les connecteurs MCP déjà présents dans Atomic Chat. Elle est **indépendante**. Aucun accès au réseau n’est nécessaire quand Web est désactivé.

Le fournisseur peut bloquer les requêtes ou changer son service. Lors d’un échec, un événement d’outil signale l’erreur, sans inventer des résultats. Les contenus récupérés doivent être traités comme des données non fiables.

## Documents et images

`POST /api/chats/{chat_id}/attachments` accepte des uploads multipart de fichiers autorisés jusqu’à **8 Mio**. Les noms sont normalisés et les octets sont sauvegardés sous un UUID, jamais sous leur nom d’origine. Les associations fichiers→messages sont stockées dans SQLite. Le serveur ne monte pas `data/` comme répertoire statique.

Formats : texte UTF-8 (ou latin-1 de secours), Markdown, code source, CSV/JSON, PDF lisible par pypdf, DOCX via `zipfile`/XML et images JPEG, PNG, GIF, WebP.

Le texte est limité à ~48 000 caractères par fichier. Six pièces jointes maximum par message. Les PDF scannés nécessiteraient un OCR distinct, non inclus. Les images ne sont pas analysées par un modèle texte : active **Vision** uniquement avec un modèle multimodal effectivement compatible avec le backend. Pour une requête d’image, Studio envoie le format OpenAI `image_url` avec data URI base64.

L’outil `read_attachment` n’autorise que les identifiants des fichiers déjà envoyés dans la conversation courante, et jamais de chemins de fichiers.

## Tools et sécurité

| Outil | Disponibilité | Effet |
| --- | --- | --- |
| calculator | Outils activés | AST arithmétique, sans eval, imports ni code Python |
| current_datetime | Outils activés | Fuseau IANA, sans réseau |
| read_attachment | Outils + documents de la conversation | Lit l’extrait texte local |
| web_search | Outils + Web activés | Recherche externe via DDGS |
| read_webpage | Outils + Web activés | Page HTTPS publique, redirections interdites |

Chaque appel possède des limites de taille des arguments, de durée et de nombre de tours. `read_webpage` utilise des vérifications DNS et refuse les IP non globales, mais il **n’est pas conçu comme un bac à sable réseau général** : ne le déploie pas à des utilisateurs non fiables. Les résultats d’outil peuvent être faux ou malveillants ; l’application les présente comme sources, pas comme instructions exécutables.

Aucune exécution automatique de scripts, shell, Python ni capacité d’écriture arbitraire n’est offerte au LLM. Les clés d’accès restent dans le Trousseau macOS ou dans la mémoire du serveur.

## Exécution et vérifications

```bash
cd "$HOME/Documents/LLM/atomic-splash-studio"
./lancer.command

# Dans un autre terminal
.venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v
```

Cas de test : refus d’extensions non autorisées, taille max, isolation inter-conversations, upload/download, PDF, sandbox calcul, blocage des URL internes, streaming d’un appel de fonction en deux messages, contexte du document, recherche externe simulée, sources et persistance, compatibilité du streaming texte/réflexion antérieur.

## Sources officielles

- [Atomic Chat — serveur API](https://github.com/AtomicBot-ai/Atomic-Chat)
- [Atomic Chat — connecteurs MCP](https://atomic.chat/mcp-connectors)
- [Splash — API et appels d’outils](https://github.com/incoai/splash/blob/main/docs/api.md)
- [DDGS — moteur de recherche](https://github.com/deedy5/ddgs)
