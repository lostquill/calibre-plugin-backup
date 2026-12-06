#!/usr/bin/env python
# Module Calibre « Sauvegarder » : logique de sauvegarde.
#
# Ce fichier ne dépend ni de Calibre ni de Qt : il se teste tout seul
# (voir tests/test_logique.py). Règles de sécurité appliquées ici :
#   - on écrit d'abord dans un dossier temporaire « .en_cours_backup_MM_YYYY »
#     sur le disque cible, on vérifie, puis seulement on met en place ;
#   - rien n'est supprimé tant que la nouvelle sauvegarde n'est pas vérifiée ;
#   - on ne touche qu'aux dossiers nommés exactement backup_MM_YYYY, et
#     seulement dans calibre_metadata_backups et calibre_config_backups ;
#   - la sauvegarde qui vient d'être créée n'est jamais supprimée.

import datetime
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import time
import traceback

SOUS_DOSSIER_EXPORT = 'calibre_metadata_backups'
SOUS_DOSSIER_CONFIG = 'calibre_config_backups'
SOUS_DOSSIERS = {'export': SOUS_DOSSIER_EXPORT, 'config': SOUS_DOSSIER_CONFIG}

MOTIF = re.compile(r'^backup_(\d{2})_(\d{4})$')
PREFIXE_EN_COURS = '.en_cours_'
PREFIXE_ANCIENNE = '.ancienne_'

# Format des fichiers part-NNNN.calibre-data (identique à calibre.utils.exim.Exporter)
MOTIF_PARTIE = re.compile(r'^part-(\d{4,})\.calibre-data$')
FMT_FIN_PARTIE = '!II?'   # numéro de partie, version, « dernière partie »
FMT_TAILLE_INDEX = '!Q'
TAILLE_FIN = struct.calcsize(FMT_FIN_PARTIE)
TAILLE_TAILLE_INDEX = struct.calcsize(FMT_TAILLE_INDEX)


class ErreurSauvegarde(Exception):
    '''Erreur expliquée en français, à montrer telle quelle.'''


class Annulation(Exception):
    '''L'utilisatrice a cliqué sur Annuler.'''


class NonMonte(ErreurSauvegarde):
    '''Le dossier de base du disque n'existe pas (disque non monté).'''


# ---------------------------------------------------------------- noms et tri

def nom_sauvegarde(date=None):
    date = date or datetime.date.today()
    return f'backup_{date.month:02d}_{date.year:04d}'


def cle_tri(nom):
    '''(année, mois) pour un nom backup_MM_YYYY valide, sinon None.'''
    m = MOTIF.match(nom)
    if not m:
        return None
    mois, annee = int(m.group(1)), int(m.group(2))
    if not 1 <= mois <= 12:
        return None
    return annee, mois


def trier_recents_d_abord(noms):
    return sorted((n for n in noms if cle_tri(n)), key=cle_tri, reverse=True)


def lister_sauvegardes(racine):
    '''Dossiers backup_MM_YYYY de racine, du plus récent au plus ancien.'''
    try:
        noms = [n for n in os.listdir(racine) if os.path.isdir(os.path.join(racine, n))]
    except FileNotFoundError:
        return []
    return trier_recents_d_abord(noms)


def a_supprimer(noms, garder, courant):
    '''Sauvegardes à supprimer pour n'en garder que `garder` (0 = tout garder).
    `courant` (celle qui vient d'être créée) n'est jamais dans le résultat.'''
    if not garder or garder < 1:
        return []
    tries = trier_recents_d_abord(noms)
    return [n for n in tries[garder:] if n != courant]


def est_monte(dossier_base):
    return bool(dossier_base) and os.path.isdir(dossier_base)


# ------------------------------------------------------------------ affichage

def format_taille(octets):
    octets = float(octets or 0)
    for unite in ('octets', 'Ko', 'Mo', 'Go'):
        if octets < 1024 or unite == 'Go':
            if unite == 'octets':
                return f'{int(octets)} octets'
            return f'{octets:.1f} {unite}'.replace('.', ',')
        octets /= 1024


def format_duree(secondes):
    secondes = int(round(secondes or 0))
    if secondes < 60:
        return f'{secondes} s'
    m, s = divmod(secondes, 60)
    if m < 60:
        return f'{m} min {s:02d} s'
    h, m = divmod(m, 60)
    return f'{h} h {m:02d} min'


def taille_dossier(chemin, exclure_premier_niveau=()):
    '''(nombre de fichiers, octets) d'un dossier.'''
    exclure = {e.lower() for e in exclure_premier_niveau}
    nb = total = 0
    for dirpath, dirnames, filenames in os.walk(chemin):
        if exclure and os.path.normcase(dirpath) == os.path.normcase(chemin):
            dirnames[:] = [d for d in dirnames if d.lower() not in exclure]
        for f in filenames:
            try:
                total += os.path.getsize(os.path.join(dirpath, f))
                nb += 1
            except OSError:
                pass
    return nb, total


# ---------------------------------------------------- suppressions surveillées

def _garde(racine, nom):
    '''Refuse toute suppression/renommage hors des dossiers de sauvegarde.'''
    base = os.path.basename(os.path.normpath(racine))
    if base not in SOUS_DOSSIERS.values():
        raise ErreurSauvegarde(f'Sécurité : « {racine} » n\'est pas un dossier de sauvegarde du module.')
    reste = nom
    for prefixe in (PREFIXE_EN_COURS, PREFIXE_ANCIENNE):
        if nom.startswith(prefixe):
            reste = nom[len(prefixe):]
            break
    if cle_tri(reste) is None or os.path.basename(nom) != nom:
        raise ErreurSauvegarde(f'Sécurité : « {nom} » n\'est pas un nom de sauvegarde backup_MM_YYYY.')


def _rmtree(chemin):
    def encore(func, p, exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    shutil.rmtree(chemin, onexc=encore)


def supprimer_sauvegarde(racine, nom):
    _garde(racine, nom)
    _rmtree(os.path.join(racine, nom))


def _renommer(racine, ancien, nouveau, essais=5):
    _garde(racine, ancien)
    _garde(racine, nouveau)
    for i in range(essais):
        try:
            os.rename(os.path.join(racine, ancien), os.path.join(racine, nouveau))
            return
        except PermissionError:
            # un antivirus ou l'Explorateur tient parfois le dossier une seconde
            if i == essais - 1:
                raise
            time.sleep(1)


def reparer(racine, journal=lambda s: None):
    '''Nettoie les restes d'une sauvegarde interrompue (coupure, plantage).'''
    try:
        noms = os.listdir(racine)
    except FileNotFoundError:
        return
    for nom in noms:
        if nom.startswith(PREFIXE_ANCIENNE) and cle_tri(nom[len(PREFIXE_ANCIENNE):]):
            final = nom[len(PREFIXE_ANCIENNE):]
            if os.path.exists(os.path.join(racine, final)):
                supprimer_sauvegarde(racine, nom)
                journal(f'Reste d\'une ancienne opération supprimé : {nom}')
            else:
                _renommer(racine, nom, final)
                journal(f'Sauvegarde {final} remise en place après une opération interrompue.')
    for nom in noms:
        if nom.startswith(PREFIXE_EN_COURS) and cle_tri(nom[len(PREFIXE_EN_COURS):]):
            supprimer_sauvegarde(racine, nom)
            journal(f'Dossier temporaire incomplet supprimé : {nom}')


# -------------------------------------------------------- une sauvegarde sûre

def sauvegarder(dossier_base, sorte, garder, remplir, verifier, *, date=None,
                simulation=False, besoin_octets=0, journal=lambda s: None):
    '''Crée (ou remplace) backup_MM_YYYY dans dossier_base/<sous-dossier de sorte>.

    remplir(tmp)        écrit la sauvegarde dans le dossier temporaire, renvoie des infos ;
    verifier(tmp, infos) lève une exception si la sauvegarde n'est pas bonne.
    Renvoie un dictionnaire de résultat. En cas d'échec, rien n'est supprimé.'''
    if not est_monte(dossier_base):
        raise NonMonte(f'Dossier introuvable : {dossier_base} (disque non monté ?)')
    racine = os.path.join(dossier_base, SOUS_DOSSIERS[sorte])
    nom = nom_sauvegarde(date)
    final = os.path.join(racine, nom)
    tmp_nom, anc_nom = PREFIXE_EN_COURS + nom, PREFIXE_ANCIENNE + nom
    tmp = os.path.join(racine, tmp_nom)
    existe = os.path.isdir(final)
    res = {'dossier': final, 'nom': nom, 'remplacee': existe, 'supprimees': [],
           'avertissements': [], 'nb_fichiers': 0, 'octets': 0}

    if simulation:
        journal(f'[simulation] écrirait d\'abord dans : {tmp}')
        journal(f'[simulation] puis {"remplacerait" if existe else "créerait"} : {final}')
        futurs = set(lister_sauvegardes(racine)) | {nom}
        res['supprimees'] = a_supprimer(futurs, garder, nom)
        for n in res['supprimees']:
            journal(f'[simulation] supprimerait : {os.path.join(racine, n)}')
        res['octets'] = besoin_octets
        return res

    os.makedirs(racine, exist_ok=True)
    reparer(racine, journal)
    if besoin_octets:
        libre = shutil.disk_usage(racine).free
        if libre < besoin_octets * 1.02 + 50 * 1024 * 1024:
            raise ErreurSauvegarde(
                f'Pas assez de place sur le disque : il faut environ {format_taille(besoin_octets)}, '
                f'il reste {format_taille(libre)}.')

    os.mkdir(tmp)
    try:
        journal(f'Écriture dans le dossier temporaire {tmp}')
        infos = remplir(tmp)
        journal('Vérification de la nouvelle sauvegarde…')
        verif = verifier(tmp, infos) or {}
    except BaseException:
        # échec ou annulation : on retire le temporaire, on ne touche à rien d'autre
        try:
            supprimer_sauvegarde(racine, tmp_nom)
        except OSError:
            pass
        raise
    res.update(verif)

    # mise en place : l'ancienne du mois n'est supprimée qu'une fois la nouvelle en place
    if existe:
        _renommer(racine, nom, anc_nom)
    try:
        _renommer(racine, tmp_nom, nom)
    except BaseException:
        if existe:
            _renommer(racine, anc_nom, nom)
        raise
    journal(f'Sauvegarde en place : {final}')
    if existe:
        try:
            supprimer_sauvegarde(racine, anc_nom)
            journal(f'Ancienne sauvegarde du mois remplacée : {nom}')
        except OSError as e:
            res['avertissements'].append(f'L\'ancienne version de {nom} n\'a pas pu être retirée ({e}) ; '
                                         f'elle le sera à la prochaine sauvegarde.')

    # rotation : seulement après un succès, jamais la sauvegarde du mois courant
    for n in a_supprimer(lister_sauvegardes(racine), garder, nom):
        try:
            supprimer_sauvegarde(racine, n)
            res['supprimees'].append(n)
            journal(f'Rotation : supprimée {n}')
        except OSError as e:
            res['avertissements'].append(f'{n} n\'a pas pu être supprimée ({e}).')
    if not res['octets']:
        res['nb_fichiers'], res['octets'] = taille_dossier(final)
    return res


def expliquer_erreur(e, dossier_base):
    if isinstance(e, ErreurSauvegarde):
        return str(e)
    if isinstance(e, OSError) and (e.errno == errno.ENOSPC or getattr(e, 'winerror', None) in (39, 112)):
        return 'Disque plein : la sauvegarde n\'a pas pu être écrite. Rien n\'a été supprimé.'
    if not est_monte(dossier_base):
        return 'Le disque n\'est plus accessible (retiré ou démonté pendant la copie ?). Rien n\'a été supprimé.'
    return f'{type(e).__name__} : {e}'


def lancer_sur_disques(disques, sorte, remplir, verifier, *, besoin_octets=0, date=None,
                       simulation=False, abort=None, progress=None, journal=lambda s: None):
    '''Fait la sauvegarde sur chaque disque ; une erreur sur l'un n'arrête pas l'autre.
    disques : liste de dictionnaires {'nom', 'dossier', 'garder'}.
    remplir(tmp, disque) et verifier(tmp, infos) : voir sauvegarder().'''
    resultats = []
    annule = False
    for i, d in enumerate(disques):
        r = {'disque': d['nom'], 'base': d['dossier'], 'statut': 'ok', 'message': '', 'detail': '',
             'supprimees': [], 'avertissements': [], 'octets': 0, 'nb_fichiers': 0, 'duree': 0,
             'remplacee': False, 'dossier': ''}
        resultats.append(r)
        if annule or (abort is not None and abort.is_set()):
            annule = True
            r['statut'], r['message'] = 'annule', 'Annulée avant de commencer.'
            continue
        if progress:
            progress(f'Disque {d["nom"]}', i, len(disques))
        journal(f'=== Disque {d["nom"]} ({d["dossier"]}) ===')
        debut = time.monotonic()
        try:
            r.update(sauvegarder(d['dossier'], sorte, d.get('garder', 0),
                                 lambda tmp: remplir(tmp, d), verifier, date=date,
                                 simulation=simulation, besoin_octets=besoin_octets, journal=journal))
            if simulation:
                r['statut'] = 'simulation'
        except NonMonte as e:
            r['statut'], r['message'] = 'non_monte', str(e)
        except Annulation:
            annule = True
            r['statut'], r['message'] = 'annule', 'Annulée : rien n\'a été modifié sur ce disque.'
        except Exception as e:
            r['statut'], r['message'] = 'erreur', expliquer_erreur(e, d['dossier'])
            r['detail'] = traceback.format_exc()
            r['api_changee'] = bool(getattr(e, 'api_changee', False))
        r['duree'] = time.monotonic() - debut
        if r['message']:
            journal(r['message'])
    if progress:
        progress('Terminé', len(disques), len(disques))
    return resultats


def texte_resume(resultats, sorte, simulation=False):
    '''(niveau, titre, lignes) ; niveau = 'ok', 'attention' ou 'erreur'.'''
    quoi = 'Export de toutes les données' if sorte == 'export' else 'Export de la configuration'
    lignes = []
    nb_ok = 0
    for r in resultats:
        nom = r['disque']
        if r['statut'] == 'ok':
            nb_ok += 1
            unite = 'partie(s)' if sorte == 'export' else 'fichier(s)'
            lignes.append(f'{nom} : sauvegarde réussie et vérifiée ({format_taille(r["octets"])}, '
                          f'{r["nb_fichiers"]} {unite}, {format_duree(r["duree"])}) dans {r["dossier"]}')
            if r['remplacee']:
                lignes.append(f'{nom} : la sauvegarde précédente du même mois a été remplacée.')
        elif r['statut'] == 'simulation':
            lignes.append(f'{nom} : {"remplacerait" if r["remplacee"] else "créerait"} {r["dossier"]} '
                          f'(environ {format_taille(r["octets"])}).')
        elif r['statut'] == 'non_monte':
            lignes.append(f'{nom} : non monté, rien n\'a été fait sur ce disque ({r["base"]} introuvable).')
        elif r['statut'] == 'annule':
            lignes.append(f'{nom} : {r["message"]}')
        else:
            lignes.append(f'{nom} : ÉCHEC. {r["message"]}')
        verbe = 'supprimerait' if r['statut'] == 'simulation' else 'supprimée'
        for n in r['supprimees']:
            lignes.append(f'{nom} : {verbe} : {n}')
        for a in r['avertissements']:
            lignes.append(f'{nom} : attention : {a}')
    if simulation:
        return 'ok', f'SIMULATION ({quoi.lower()}) : rien n\'a été écrit ni supprimé', lignes
    if nb_ok == len(resultats):
        return 'ok', f'{quoi} : terminé', lignes
    if nb_ok:
        return 'attention', f'{quoi} : terminé en partie', lignes
    if all(r['statut'] == 'annule' for r in resultats):
        return 'attention', f'{quoi} : annulé, rien n\'a été modifié', lignes
    return 'erreur', f'{quoi} : aucune sauvegarde faite', lignes


# ----------------------------------------------------- copie de configuration

def lister_fichiers(src, exclure=('caches',)):
    '''(dossiers, fichiers) en chemins relatifs ; `exclure` = dossiers du premier niveau.'''
    exclure = {e.lower() for e in exclure}
    dossiers, fichiers = [], []
    for dirpath, dirnames, filenames in os.walk(src):
        if os.path.normcase(dirpath) == os.path.normcase(src):
            dirnames[:] = [d for d in dirnames if d.lower() not in exclure]
        rel = os.path.relpath(dirpath, src)
        if rel != '.':
            dossiers.append(rel)
        for f in filenames:
            fichiers.append(os.path.normpath(os.path.join(rel, f)))
    return dossiers, fichiers


def copier_config(src, dest, abort=None, progress=None, exclure=('caches',)):
    '''Copie src vers dest (sans `exclure`). Renvoie {'attendu': {relatif: taille}, 'ignores': [...]}.'''
    dossiers, fichiers = lister_fichiers(src, exclure)
    for d in dossiers:
        os.makedirs(os.path.join(dest, d), exist_ok=True)
    attendu, ignores = {}, []
    for i, rel in enumerate(fichiers):
        if abort is not None and abort.is_set():
            raise Annulation()
        if progress:
            progress(rel, i, len(fichiers))
        s, d = os.path.join(src, rel), os.path.join(dest, rel)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        for essai in range(3):
            try:
                shutil.copy2(s, d)
                taille = os.path.getsize(s)
                if os.path.getsize(d) == taille:
                    attendu[rel] = taille
                    break
                # le fichier a changé pendant la copie (Calibre ouvert) : on recommence
            except FileNotFoundError:
                if not os.path.isdir(dest):
                    raise  # c'est la destination qui a disparu
                ignores.append(rel)  # fichier temporaire de Calibre disparu entre-temps
                break
            except PermissionError:
                if essai == 2:
                    raise
            time.sleep(0.5)
        else:
            raise ErreurSauvegarde(f'Le fichier {rel} change sans arrêt, copie impossible.')
    if progress:
        progress('', len(fichiers), len(fichiers))
    return {'attendu': attendu, 'ignores': ignores}


def verifier_copie(dest, infos):
    '''Compare la copie (nombre de fichiers et tailles) à ce qui a été lu dans la source.'''
    attendu = infos['attendu']
    _, presents = lister_fichiers(dest, exclure=())
    presents = set(presents)
    manquants = sorted(set(attendu) - presents)
    en_trop = sorted(presents - set(attendu))
    if manquants or en_trop:
        raise ErreurSauvegarde(f'Vérification échouée : {len(manquants)} fichier(s) manquant(s), '
                               f'{len(en_trop)} en trop (ex. {(manquants + en_trop)[0]}).')
    total = 0
    for rel, taille in attendu.items():
        reel = os.path.getsize(os.path.join(dest, rel))
        if reel != taille:
            raise ErreurSauvegarde(f'Vérification échouée : {rel} fait {reel} octets au lieu de {taille}.')
        total += reel
    if not attendu:
        raise ErreurSauvegarde('Vérification échouée : aucun fichier copié.')
    return {'nb_fichiers': len(attendu), 'octets': total}


# ------------------------------------------- vérification d'un export Calibre

def verifier_export(dossier, approfondi=False, bibliotheques_attendues=None, abort=None, progress=None):
    '''Vérifie un export « part-NNNN.calibre-data » : toutes les parties présentes,
    numérotation continue, index JSON lisible dans la dernière, tailles cohérentes
    avec l'index. approfondi=True relit tout et contrôle l'empreinte de chaque fichier.'''
    def echec(msg):
        raise ErreurSauvegarde('Vérification de l\'export échouée : ' + msg)

    parties = {}
    for nom in os.listdir(dossier):
        m = MOTIF_PARTIE.match(nom)
        if not m:
            echec(f'fichier inattendu « {nom} ».')
        parties[int(m.group(1))] = os.path.join(dossier, nom)
    if not parties:
        echec('aucun fichier part-NNNN.calibre-data.')
    n = max(parties)
    if sorted(parties) != list(range(1, n + 1)):
        echec('la numérotation des parties n\'est pas continue (il en manque).')

    tailles, version0 = {}, None
    for num in range(1, n + 1):
        taille = os.path.getsize(parties[num])
        if taille < TAILLE_FIN:
            echec(f'la partie {num} est trop petite.')
        with open(parties[num], 'rb') as f:
            f.seek(-TAILLE_FIN, os.SEEK_END)
            numero, version, derniere = struct.unpack(FMT_FIN_PARTIE, f.read(TAILLE_FIN))
        if numero != num:
            echec(f'la partie {num} porte le numéro interne {numero}.')
        version0 = version if version0 is None else version0
        if version != version0:
            echec('les parties n\'ont pas toutes la même version.')
        if derniere != (num == n):
            echec(f'la partie {num} est incomplète ou la dernière partie manque.')
        tailles[num] = taille

    fin = TAILLE_FIN + TAILLE_TAILLE_INDEX
    if tailles[n] < fin:
        echec('la dernière partie ne contient pas d\'index.')
    with open(parties[n], 'rb') as f:
        f.seek(-fin, os.SEEK_END)
        (taille_index,) = struct.unpack(FMT_TAILLE_INDEX, f.read(TAILLE_TAILLE_INDEX))
        if taille_index + fin > tailles[n]:
            echec('la taille de l\'index est incohérente.')
        f.seek(-fin - taille_index, os.SEEK_END)
        brut = f.read(taille_index)
    try:
        index = json.loads(brut)
    except ValueError:
        echec('l\'index (JSON) de la dernière partie est illisible.')
    fm = index.get('file_metadata') if isinstance(index, dict) else None
    if not isinstance(fm, dict) or not fm:
        echec('l\'index ne décrit aucun fichier.')
    if not isinstance(index.get('libraries'), dict) or not index['libraries']:
        echec('l\'index ne contient aucune bibliothèque.')
    if not index.get('config_dir'):
        echec('l\'index ne contient pas la configuration de Calibre.')
    if bibliotheques_attendues is not None:
        attendues = {os.path.normcase(os.path.abspath(p)) for p in bibliotheques_attendues}
        if set(index['libraries']) != attendues:
            echec('les bibliothèques exportées ne sont pas celles attendues.')

    # tailles : chaque fichier de l'index doit tenir dans les parties de données (1 à n-1)
    donnees = {num: tailles[num] - TAILLE_FIN for num in range(1, n)}
    debut_partie, cumul = {}, 0
    for num in range(1, n):
        debut_partie[num] = cumul
        cumul += donnees[num]
    total_donnees = cumul
    somme = 0
    fichiers = []
    for cle, valeur in fm.items():
        try:
            partie, pos, taille, empreinte = valeur[0], valeur[1], valeur[2], valeur[3]
            ok = partie in donnees and 0 <= pos <= donnees[partie] and taille >= 0
        except (TypeError, IndexError):
            ok = False
        if not ok:
            echec(f'l\'entrée « {cle} » de l\'index est invalide.')
        debut = debut_partie[partie] + pos
        if debut + taille > total_donnees:
            echec(f'« {cle} » dépasse la fin des données (export tronqué ?).')
        somme += taille
        fichiers.append((debut, taille, empreinte, cle))
    if somme > total_donnees:
        echec('l\'index annonce plus de données que les parties n\'en contiennent.')

    if approfondi:
        fichiers.sort()
        fait = 0
        ouvert_num, ouvert = None, None
        try:
            for debut, taille, empreinte, cle in fichiers:
                if abort is not None and abort.is_set():
                    raise Annulation()
                h = hashlib.sha1()
                num = max(k for k in debut_partie if debut_partie[k] <= debut) if taille else None
                pos, reste = (debut - debut_partie[num], taille) if taille else (0, 0)
                while reste > 0:
                    if pos >= donnees[num]:
                        num, pos = num + 1, 0
                        continue
                    if ouvert_num != num:
                        if ouvert:
                            ouvert.close()
                        ouvert, ouvert_num = open(parties[num], 'rb'), num
                    ouvert.seek(pos)
                    bloc = ouvert.read(min(reste, donnees[num] - pos, 4 * 1024 * 1024))
                    if not bloc:
                        echec(f'lecture impossible de « {cle} ».')
                    h.update(bloc)
                    pos += len(bloc)
                    reste -= len(bloc)
                    fait += len(bloc)
                    if progress:
                        progress('Relecture complète de l\'export', fait >> 20, max(1, somme >> 20))
                if h.hexdigest() != empreinte:
                    echec(f'« {cle} » est abîmé (empreinte différente).')
        finally:
            if ouvert:
                ouvert.close()

    return {'nb_fichiers': n, 'octets': sum(tailles.values()), 'nb_fichiers_index': len(fm),
            'bibliotheques': sorted(index['libraries'])}


# ------------------------------------------- restauration de la configuration

CATEGORIES = (
    ('modules', 'Modules d\'extension et leurs réglages'),
    ('presentation', 'Barres d\'outils et disposition des fenêtres'),
    ('icones', 'Icônes personnalisées'),
    ('autres', 'Autres réglages (conversion, visionneur, polices, e-mail…)'),
    ('global', 'Réglages généraux, dont le chemin de la bibliothèque (global.py.json)'),
)
CATEGORIES_PAR_DEFAUT = ('modules', 'presentation', 'icones', 'autres')
# le module lui-même et ses réglages (chemins des disques) ne sont jamais remplacés
PROTEGES = ('plugins/sauvegarder.zip', 'plugins/sauvegarder.json')
NOM_MODULE = 'Sauvegarder'


def categorie_config(rel):
    r = rel.replace('\\', '/').lower()
    premier = r.split('/')[0]
    if premier == 'plugins' or r == 'customize.py.json':
        return 'modules'
    if r in ('gui.json', 'gui.py.json'):
        return 'presentation'
    if premier in ('tb_icons', 'cc_icons'):
        return 'icones'
    if r == 'global.py.json':
        return 'global'
    return 'autres'


def sauvegardes_config_disponibles(disques):
    '''[(nom du disque, nom backup_MM_YYYY, chemin)] des disques montés, plus récentes d'abord.'''
    ans = []
    for d in disques:
        if not est_monte(d['dossier']):
            continue
        racine = os.path.join(d['dossier'], SOUS_DOSSIER_CONFIG)
        for nom in lister_sauvegardes(racine):
            ans.append((d['nom'], nom, os.path.join(racine, nom)))
    ans.sort(key=lambda x: cle_tri(x[1]), reverse=True)
    return ans


def plan_restauration(dossier_sauvegarde, categories):
    '''Fichiers (chemins relatifs) qui seraient recopiés, par catégorie choisie.'''
    if not os.path.isdir(dossier_sauvegarde):
        raise ErreurSauvegarde(f'Sauvegarde introuvable : {dossier_sauvegarde}')
    _, fichiers = lister_fichiers(dossier_sauvegarde)
    plan = {c: [] for c in categories}
    for rel in fichiers:
        if rel.replace('\\', '/').lower() in PROTEGES:
            continue
        c = categorie_config(rel)
        if c in plan:
            plan[c].append(rel)
    return plan


def _adapter_customize(chemin, config_dir, entree_module):
    '''Après restauration de customize.py.json : garde le module Sauvegarder inscrit et
    fait pointer chaque module vers le dossier plugins de CET ordinateur.'''
    with open(chemin, encoding='utf-8') as f:
        data = json.load(f)
    plugins = data.setdefault('plugins', {})
    for nom, p in list(plugins.items()):
        local = os.path.join(config_dir, 'plugins', os.path.basename(str(p).replace('\\', '/')))
        if os.path.exists(local):
            plugins[nom] = local
    if entree_module:
        plugins[NOM_MODULE] = entree_module
        for cle in ('disabled_plugins',):
            v = data.get(cle)
            if isinstance(v, dict) and NOM_MODULE in v.get('__value__', []):
                v['__value__'].remove(NOM_MODULE)
    with open(chemin, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, sort_keys=True, ensure_ascii=False)


def restaurer_config(dossier_sauvegarde, config_dir, fichiers, dossier_securite, journal=lambda s: None):
    '''Recopie `fichiers` de la sauvegarde vers config_dir (Calibre doit être FERMÉ).
    1. copie de sécurité complète de la configuration actuelle dans dossier_securite, vérifiée ;
    2. copie des fichiers ; en cas d'erreur, la configuration est remise comme avant.'''
    if not fichiers:
        raise ErreurSauvegarde('Rien à restaurer.')
    for rel in fichiers:
        if not os.path.isfile(os.path.join(dossier_sauvegarde, rel)):
            raise ErreurSauvegarde(f'Fichier absent de la sauvegarde : {rel}. Rien n\'a été modifié.')
    if os.path.exists(dossier_securite):
        raise ErreurSauvegarde(f'Le dossier de sécurité existe déjà : {dossier_securite}')
    os.makedirs(dossier_securite)
    avant = copier_config(config_dir, dossier_securite)
    verifier_copie(dossier_securite, avant)
    journal(f'Copie de sécurité de la configuration actuelle : {dossier_securite} ({len(avant["attendu"])} fichiers)')

    entree_module = None
    try:
        with open(os.path.join(config_dir, 'customize.py.json'), encoding='utf-8') as f:
            entree_module = json.load(f).get('plugins', {}).get(NOM_MODULE)
    except (OSError, ValueError):
        pass

    faits = []
    try:
        for rel in fichiers:
            s, d = os.path.join(dossier_sauvegarde, rel), os.path.join(config_dir, rel)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            faits.append(rel)
            shutil.copy2(s, d)
            if os.path.getsize(d) != os.path.getsize(s):
                raise ErreurSauvegarde(f'{rel} : copie incomplète.')
        # une fois tous les modules copiés : inscription des modules adaptée à cet ordinateur
        for rel in fichiers:
            if rel.replace('\\', '/').lower() == 'customize.py.json':
                _adapter_customize(os.path.join(config_dir, rel), config_dir, entree_module)
    except BaseException as e:
        journal(f'Erreur pendant la restauration ({e}) : remise en état…')
        for rel in faits:
            d = os.path.join(config_dir, rel)
            try:
                if rel in avant['attendu']:
                    shutil.copy2(os.path.join(dossier_securite, rel), d)
                elif os.path.exists(d):
                    os.remove(d)
            except OSError as e2:
                journal(f'  {rel} n\'a pas pu être remis ({e2}) ; il est dans {dossier_securite}')
        raise ErreurSauvegarde(f'La restauration a échoué ({expliquer_erreur(e, dossier_sauvegarde)}). '
                               f'La configuration a été remise comme avant.') from e
    journal(f'{len(fichiers)} fichier(s) restauré(s) depuis {dossier_sauvegarde}')
    return {'nb_fichiers': len(fichiers), 'securite': dossier_securite}
