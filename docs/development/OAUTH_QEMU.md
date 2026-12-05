# OpenAI OAuth in QEMU — procédure validée sous Windows 11

> **Parcours réellement réussi le 5 décembre 2026**, avec Genesis `1267e44`, Debian 13.8 amd64 netinst dans QEMU 11.1.0, WHPX et le navigateur Windows. Cette méthode utilise la CLI depuis SSH, pas la TUI, pour éviter les difficultés de copier-coller. Elle ne nécessite aucun navigateur ni bureau dans Debian.

## Prérequis

- VM Debian démarrée depuis son disque QCOW2, Genesis installé avec l'extra OAuth (voir [First Boot](FIRST_BOOT.md)).
- Compte normal `genesis`, serveur SSH opérationnel et redirection QEMU `127.0.0.1:2222` vers le port 22 de Debian.
- Client OpenSSH et navigateur sur Windows, compte ChatGPT éligible.
- Fermer la TUI Genesis et annuler toute tentative OAuth précédente avec Ctrl+C puis /exit. Ne pas lancer deux tentatives simultanées.

## Assistant PowerShell 5.1 — à valider sur Windows

Mettre à jour et réinstaller Genesis dans la VM, puis vérifier une première fois
l'empreinte SSH suivant le [guide First Boot](FIRST_BOOT.md). Configurer une clé
SSH Windows (ou son agent) : `ssh -o BatchMode=yes -p 2222 genesis@127.0.0.1 true`
doit réussir sans invite. Ne pas désactiver la vérification des clés d'hôte.

Dans PowerShell, depuis le dépôt Windows à jour :

```powershell
.\scripts\qemu\windows\connect-oauth.ps1
```

Le script préserve un profil déjà connecté. Utiliser `-Consent` si le profil est
connecté sans la permission plan, ou `-Profile NOM` pour une recette distincte
(dans la VM, lancer ensuite Genesis avec `GENESIS_OPENAI_PROFILE=NOM`). Le script
ouvre deux connexions SSH non interactives. Il reçoit l'URL en mémoire par un
canal JSON privé, attend le transfert local exact puis ouvre le navigateur.
Ctrl+C ferme les connexions ; la VM annule la tentative si le canal ferme.
L'URL n'est pas affichée par le script ni écrite dans un fichier ; le navigateur
reste soumis à ses propres règles d'historique et à la politique du poste.
Le script n'exporte aucun credential de la VM. Ne jamais lancer `--ssh-json`
pour l'enregistrer avec `Tee-Object`, une redirection fichier ou une transcription.

En cas d'erreur, notamment si l'on utilise un mot de passe SSH, reprendre la
procédure manuelle ci-dessous, déjà validée sur la machine Windows.

## 1. PowerShell A : lancer la connexion depuis Debian

Sur Windows, ouvrir PowerShell :

```powershell
ssh -p 2222 genesis@127.0.0.1
```

Lors de la première connexion, vérifier l'empreinte de la clé SSH depuis la console Debian avant de l'accepter. Dans le Bash Debian obtenu :

```bash
GENESIS_OAUTH_HEADLESS=1 ~/.local/bin/genesis-contact login
```

**Laisser cette session ouverte.** La CLI affiche une URL officielle complète sur `https://auth.openai.com/...`. Dans le terminal classique, sélectionner et copier l'URL entière (sans le texte introductif), contrairement à la TUI Textual qui capture la souris et le clavier. Si l'URL est visuellement repliée, vérifier que le texte copié ne contient pas de retours à la ligne supplémentaires.

Le paramètre final `redirect_uri` contient le port dynamique. Exemple anonymisé :

```text
redirect_uri=http%3A%2F%2F127.0.0.1%3A35485%2Fauth%2Fcallback
```

Ici, le port est **35485**. C'était le port de la recette réussie, **pas une constante**. Le délai de callback est de 180 secondes.

## 2. PowerShell B : ouvrir le tunnel sur le port exact

Ouvrir une deuxième fenêtre PowerShell sur Windows (ne pas quitter la première). Remplacer le nombre ci-dessous par celui de la tentative en cours :

```powershell
$oauthPort = 35485
ssh -N -o ExitOnForwardFailure=yes -p 2222 -L "127.0.0.1:${oauthPort}:127.0.0.1:${oauthPort}" genesis@127.0.0.1
```

Saisir le mot de passe SSH si demandé. Une fenêtre silencieuse qui reste ouverte est normale. Les deux ports doivent être identiques. Ne pas utiliser littéralement PORT ; ne pas exposer le listener sur le LAN.

## 3. Navigateur Windows : autoriser Genesis

Seulement lorsque le tunnel est actif, coller l'URL officielle complète copiée à l'étape 1 dans le navigateur Windows. Sélectionner le compte ChatGPT et autoriser l'utilisation du plan pour les requêtes éligibles.

Le navigateur revient vers `http://127.0.0.1:<port>/auth/callback` ; SSH transmet cette requête au listener de Debian. La VM conserve le vérificateur PKCE et effectue elle-même l'échange OAuth.

Dans PowerShell A, le résultat attendu est :

```text
Signed in. Using ChatGPT plan for eligible requests.
```

Ce message a été observé lors de la recette réelle. Fermer ensuite le tunnel dans PowerShell B avec Ctrl+C.

## 4. Vérifier et revenir à la console QEMU

Dans Bash via SSH (PowerShell A) :

```bash
~/.local/bin/genesis-contact status
~/.local/bin/genesis-contact models
```

Puis quitter SSH avec `exit` si souhaité. Dans la console QEMU TTY1, sous le même utilisateur Debian :

```bash
GENESIS_OAUTH_HEADLESS=1 ~/.local/bin/genesis
```

Le même profil OAuth est réutilisé. Choisir un modèle effectivement proposé par le catalogue. Le 5 décembre 2026, GPT-6 Luna (`gpt-6-luna`) a répondu dans la TUI native et exécuté successivement `system_info` et `disk_info`. Le résultat affichait Debian GNU/Linux 13 (trixie), x86_64, quatre CPU logiques, environ 3,8 Gio de RAM, 27,8 Gio de système de fichiers racine dont 25,1 Gio libres. La TUI affichait SQLite · saved, Response completed, premier texte 4,99 s et durée totale 8,56 s (mesure de ce seul tour, pas un benchmark).

## Dépannage : problèmes effectivement rencontrés

| Symptôme | Solution |
|---|---|
| Impossible de copier l'URL depuis la console QEMU ou la TUI via SSH | Quitter la TUI et utiliser la CLI `genesis-contact login` dans Bash via SSH. |
| Bad local forwarding specification | Remplacer PORT par le véritable numéro dynamique, aux deux endroits. |
| ERR_CONNECTION_REFUSED après sélection du compte | Vérifier le port de la barre d'adresse et le tunnel Windows. Dans notre essai, le port avait changé de 35549 à 35485 après une nouvelle tentative. Ouvrir le tunnel correct. Si la tentative est encore active, actualiser la page ; cela a permis de terminer notre connexion. |
| Port occupé, callback expiré ou code déjà utilisé | Annuler, fermer l'ancien tunnel, relancer la CLI et utiliser exclusivement la nouvelle URL et le nouveau port. |
| Le navigateur ne s'ouvre pas dans Debian | Normal en mode sans bureau : copier le lien depuis la CLI et l'ouvrir sous Windows. |

Pour diagnostiquer un tunnel, vérifier son écoute côté Windows avec `Get-NetTCPConnection -LocalPort $oauthPort -State Listen` dans une troisième fenêtre, et côté Debian avec `ss -ltn` dans une autre session SSH. Ne pas publier les URL temporaires, paramètres state/nonce, codes callback, identifiants d'hôte ou jetons. Ne pas copier le profil OAuth d'une autre machine. Ne pas utiliser TinyURL ou un service public équivalent.

La procédure officielle de transfert de profil dédié reste une solution de repli décrite dans [First Boot](FIRST_BOOT.md), mais n'a pas été utilisée lors de cette recette.

**Périmètre validé :** boot Debian, SSH, installation Genesis, OAuth headless via CLI et tunnel, inférence et collecteurs système dans la TUI QEMU. Restent à valider séparément : démarrage automatique TTY1, autres TTY, renouvellement dans la VM, reprise après redémarrage, Bubblewrap dans l'invité et endpoints LAN réels. L'écriture et l'exécution pilotées par le modèle restent désactivées.
