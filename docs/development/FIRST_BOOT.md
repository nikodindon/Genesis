# Genesis First Boot — Windows 11 → Debian 13 dans QEMU

**Validation Windows partielle :** le démarrage Debian, SSH, l'installation Genesis, OAuth via CLI et tunnel SSH, puis une inférence avec deux outils ont réussi le 5 décembre 2026. L'autostart et la recette complète restent à valider. Configuration cible : Ryzen 5 5500U, WHPX,
4 vCPU, 4 Gio, disque QCOW2 de 30 Gio, NAT, SSH sur `127.0.0.1:2222`.
Toutes les commandes `apt` ci-dessous sont **pour l’invité Debian uniquement**.

Voir aussi [console native Debian](CONSOLE.md) et [recette Day Zero](DAY_ZERO.md).

## 1. Installer QEMU et vérifier WHPX

Depuis [la page de téléchargement de QEMU](https://www.qemu.org/download/#windows),
suivre le lien vers une distribution Windows native 64 bits. Vérifier la signature ou
le condensat lorsqu’il est publié par le distributeur. Ajouter le dossier de QEMU au
`PATH` utilisateur si nécessaire, rouvrir PowerShell et vérifier :

```powershell
Get-Command qemu-system-x86_64, qemu-img, ssh
qemu-system-x86_64 --version
qemu-system-x86_64 -accel help
```

Si `ssh` manque, activer le **client** OpenSSH dans les fonctionnalités facultatives
Windows. Dans le Gestionnaire des tâches, vérifier « Virtualisation : activée » (sinon
activer AMD SVM dans l’UEFI). Dans un PowerShell administrateur :

```powershell
Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All
Get-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform
```

Redémarrer **Windows** si la fonctionnalité le demande. La présence de `whpx` dans la
liste indique que QEMU sait l’utiliser, pas que l’hyperviseur est opérationnel : seul
un démarrage de VM le confirme. En cas d’échec, conserver le message exact ; essayer
`-Accelerator tcg` pour distinguer un problème WHPX d’un problème d’image. TCG est plus lent.

Lors de la recette Windows, QEMU 11.2 RC2 échouait avec `0xC0000135` (dépendances
OpenSSL 3 manquantes). QEMU **11.1.0** a fonctionné. Ne pas mélanger les DLL de
distributions différentes ; réinstaller un paquet stable et complet.

## 2. Vérifier le média Debian

Télécharger l’ISO **Debian 13 amd64 netinst**, `SHA256SUMS` et `SHA256SUMS.sign` du même
répertoire via [Debian](https://www.debian.org/distrib/netinst). Suivre la
[vérification officielle](https://www.debian.org/CD/verify) : avec GnuPG (sur Windows ou
une machine de confiance), importer la clé de signature Debian CD après contrôle de
son empreinte et vérifier le manifeste :

```powershell
gpg --verify .\SHA256SUMS.sign .\SHA256SUMS
$iso = (Get-Item .\debian-13.*-amd64-netinst.iso -ErrorAction Stop).FullName
Get-FileHash -Algorithm SHA256 $iso
```

S’il y a plusieurs ISO, sélectionner un fichier précis. Comparer les 64 caractères
hexadécimaux à la ligne du **même nom de fichier** dans le manifeste vérifié. Arrêter
si la signature ou le condensat ne correspond pas.

## 3. Créer le disque et installer Debian

Dans PowerShell, depuis le dépôt Genesis sur Windows (Git ou archive officielle du dépôt),
remplacer le chemin ISO ci-dessous par celui réellement vérifié :

```powershell
cd "$HOME\Genesis"
$disk = Join-Path $HOME 'Genesis\vm\genesis-dev.qcow2'
$iso = 'C:\Users\VOTRE_NOM\Downloads\debian-13.X.Y-amd64-netinst.iso'
.\scripts\qemu\windows\create-disk.ps1 -DiskPath $disk -Size 30G
qemu-img info $disk
.\scripts\qemu\windows\install-vm.ps1 -DiskPath $disk -IsoPath $iso
```

Si PowerShell bloque les scripts, relire les fichiers et, si nécessaire, utiliser
`Unblock-File` uniquement sur ces fichiers de confiance ; ne pas désactiver globalement
la politique. Le disque est extensible jusqu’à sa taille virtuelle ; garder de la place
sur Windows. L’installateur démarre sur l’ISO une seule fois dans cette invocation.

Dans le menu Debian, choisir **Install** (texte). Régler langue, clavier, heure et
miroir. Choisir `genesis-vm` comme nom de machine, laisser le domaine vide et créer
le compte normal `genesis`. Laisser le mot de passe root vide pour permettre
l’administration avec `sudo` par le premier utilisateur. Choisir le partitionnement
assisté sur **le disque virtuel de 30 Gio**, tous les fichiers dans une partition pour
la première recette ; installer GRUB sur ce même disque virtuel. À l’écran des tâches,
décocher tous les bureaux, cocher **serveur SSH** et **utilitaires usuels du système**.

Après l’installation, laisser le premier redémarrage finir, puis quand la VM est
arrêtée, démarrer sans ISO :

```powershell
.\scripts\qemu\windows\run-vm.ps1 -DiskPath $disk
```

À la fin de l'installation réelle, l'écran est resté noir avec QEMU en pause.
Une fois l'installation terminée, fermer cette instance et relancer sans ISO a résolu le problème.

## 4. Contrôler Debian, SSH et installer Genesis

Se connecter d’abord localement sur la console QEMU, puis dans Debian :

```bash
sudo apt update
sudo apt install python3 python3-venv ca-certificates openssh-server git tmux
sudo apt install bubblewrap  # facultatif ; si indisponible, laisser le workspace désactivé
systemctl is-active ssh
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

Si SSH n’est pas actif, `sudo systemctl enable --now ssh` dans l’invité. Ouvrir un autre
PowerShell Windows et comparer l’empreinte à celle affichée sur la console avant
d’accepter la clé d’hôte :

```powershell
ssh -p 2222 genesis@127.0.0.1
```

Une fois l’accès confirmé, préférer une clé SSH personnelle, conserver un accès local
et ne pas exposer le port sur le réseau. Dans Debian, comme `genesis` (sans `sudo`) :

```bash
git clone https://github.com/nikodindon/Genesis.git "$HOME/Genesis"
cd "$HOME/Genesis"
git log -1 --oneline  # noter le commit ; pour reproduire, sélectionner un commit publié précis
bash scripts/qemu/install-genesis-debian.sh
bash scripts/qemu/install-genesis-debian.sh --check
```

Le script installe dans `~/.local/share/genesis/venv`, sans installer de paquets
système, et crée les liens `~/.local/bin/genesis` et `genesis-contact`. Il essaie une
lecture de fichier fictif sous Bubblewrap. Un échec laisse la conversation utilisable.
Si l’invité n’a pas Internet, cette installation exige de préparer les dépendances
Python ailleurs ; **une Genesis déjà installée** peut démarrer et quitter hors ligne.

## 5. Première conversation sur TTY1

Sur la **console QEMU** après connexion comme `genesis` :

```bash
GENESIS_OAUTH_HEADLESS=1 "$HOME/.local/bin/genesis"
```

**Méthode recommandée et validée :** suivre le [guide OAuth QEMU pas à pas](OAUTH_QEMU.md), en utilisant `genesis-contact login` depuis Bash via SSH. La console QEMU et la TUI Textual via SSH ont posé des difficultés de copier-coller lors de la recette réelle. Le parcours TUI ci-dessous reste une alternative à valider de bout en bout.

Choisir OpenAI OAuth à l’écran initial ou revenir à `/setup`. `/login` affiche le port,
une commande SSH et l’URL complète dans un écran temporaire. Par défaut, la commande
vise `genesis@127.0.0.1` sur le port SSH 2222. Si ces valeurs changent, configurer
`GENESIS_OAUTH_SSH_USER` et `GENESIS_OAUTH_SSH_PORT` avant le lancement.

1. Dans un **second PowerShell Windows**, lancer la commande affichée telle quelle :
   `ssh -N -o ExitOnForwardFailure=yes -p 2222 -L 127.0.0.1:PORT:127.0.0.1:PORT genesis@127.0.0.1`.
   Les deux `PORT` sont identiques et viennent de Genesis. La console SSH reste ouverte.
2. Ouvrir dans le navigateur **Windows** l’URL complète `https://auth.openai.com/...`
   affichée par Genesis. Ne modifier ni le port ni `127.0.0.1`. En cas de port occupé
   ou de fenêtre expirée, annuler avec Échap ou Ctrl+C et relancer `/login`.
3. La VM traite le callback, échange le code et garde ses propres credentials.
   Fermer le tunnel après succès. La fenêtre callback dure 180 secondes ; ne pas
   enregistrer l’URL dans un historique de commandes, une capture ou un fichier de recette.
4. Dans Genesis, utiliser `/models`, sélectionner Luna ou Sol, puis demander une
   réponse courte. Pour une observation, essayer `system_info`, puis `/inventory`.
5. Vérifier `/exit` (retour à Bash), TTY2 à TTY6 (par exemple `Ctrl+Alt+F2` dans la
   fenêtre QEMU, menu d’envoi de touches si Windows le capte), et une vraie session SSH.
   Sur `TERM=linux`, vérifier la lisibilité à petite résolution ; les couleurs dépendent
   de la palette console. Windows Terminal via SSH peut offrir un rendu plus riche.

**Repli OAuth officiel** : suivre le [parcours pour VM auto-hébergée](https://developers.openai.com/siwc/token-sharing-open-source/self-hosted-vms).
Créer et conserver d’abord un identifiant d’hôte propre à la VM. Sur une machine Linux
avec navigateur, créer **un profil Genesis dédié à cette VM**, par exemple avec
`genesis-contact --profile qemu-first-boot login`, pour le même compte/espace choisi.
Transférer uniquement le fichier du profil dédié sur SSH authentifié, sous le compte
normal, dans `~/.config/genesis/auth/` (`0700`, fichier `0600`). Ne pas copier le profil
quotidien, le `host.json` de l’autre machine ou des jetons d’un autre client. Utiliser
`GENESIS_OPENAI_PROFILE=qemu-first-boot` dans la VM et lui laisser seule les futurs
renouvellements. OpenAI ne fournit pas encore d’attribution et de révocation par hôte
pour les sessions transférées. Ne pas utiliser de raccourcisseur d’URL ni supposer un
Device Authorization Flow.

Pour préparer l’identifiant **dans la VM**, sans connexion OpenAI ni affichage de secret :

```bash
umask 077
"$HOME/.local/share/genesis/venv/bin/python" - <<'PY'
from pathlib import Path
from genesis.auth.chatgpt import CredentialStore
store = CredentialStore(Path.home() / ".config/genesis/auth", "qemu-first-boot")
with store.locked():
    store.host_id()
PY
```

## 6. Activer TTY1 seulement après la recette manuelle

Dans l’invité, installer le fragment et ajouter la ligne ci-dessous **une seule fois**
à la fin du profil de connexion Bash réellement chargé (`~/.bash_profile`, sinon
`~/.bash_login`, sinon `~/.profile`). S’il faut configurer un profil OAuth ou un port SSH
différent, exporter les variables avant cette ligne.

```bash
install -d -m 700 "$HOME/.config/genesis"
install -m 600 "$HOME/Genesis/scripts/qemu/tty1-profile.sh" "$HOME/.config/genesis/tty1-profile.sh"
```

```bash
# Ligne à ajouter au profil Bash, pas dans un fichier système :
[ -z "${BASH_VERSION:-}" ] || . "$HOME/.config/genesis/tty1-profile.sh"
```

```bash
touch "$HOME/.config/genesis/autostart-tty1"   # activer au prochain login TTY1
rm -f -- "$HOME/.config/genesis/autostart-tty1"  # désactiver depuis SSH ou un autre TTY
```

Il n’y a ni autologin, ni remplacement de `getty`, ni `exec`. Un échec de Genesis
laisse Bash accessible. Pour retirer définitivement la fonction, enlever aussi la
ligne du profil Bash.

## 7. Copier une VM arrêtée

Dans Debian, `sudo poweroff`, puis attendre la fin du processus QEMU. Dans Windows :

```powershell
$backup = Join-Path $HOME ("Genesis\backup\genesis-" + (Get-Date -Format yyyyMMdd-HHmmss) + ".qcow2")
New-Item -ItemType Directory -Force (Split-Path -Parent $backup) | Out-Null
qemu-img check $disk
Copy-Item -LiteralPath $disk -Destination $backup
qemu-img check $backup
```

Ne pas copier ou modifier le QCOW2 pendant son utilisation. Cette procédure suppose
un disque autonome (sans fichier de backing). Pour un premier essai, préférer cette
copie à des chaînes de snapshots ; restaurer sur **une copie** distincte avec la VM
éteinte. Ne pas laisser deux clones utiliser le même profil OAuth. Une image complète
contient la mémoire et éventuellement les credentials : la garder dans un emplacement
privé et chiffré, jamais dans Git. `/backup` ne sauvegarde que la mémoire SQLite.
