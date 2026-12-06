#!/usr/bin/env python
# Tests automatiques de la logique du module « Sauvegarder ».
# À lancer avec le Python de Calibre :
#   "C:\Program Files\Calibre2\calibre-debug.exe" -e tests\test_logique.py
# Tout se passe dans un dossier temporaire : aucun vrai dossier de sauvegarde n'est touché.

import datetime
import os
import shutil
import sys
import tempfile
import threading
import unittest

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(ICI))
import logique as L  # noqa: E402

DEC_2026 = datetime.date(2026, 12, 6)


def ecrire(chemin, contenu=b'x'):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, 'wb') as f:
        f.write(contenu)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='test_sauvegarder_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.base = os.path.join(self.tmp, 'disque', 'Sauvegardes')
        os.makedirs(self.base)
        self.racine = os.path.join(self.base, L.SOUS_DOSSIER_CONFIG)

    def faux(self, *noms, racine=None):
        for n in noms:
            ecrire(os.path.join(racine or self.racine, n, 'fichier.txt'), n.encode())

    def contenu(self, racine=None):
        return sorted(os.listdir(racine or self.racine))

    @staticmethod
    def remplir(marque=b'nouveau'):
        def f(tmp):
            ecrire(os.path.join(tmp, 'fichier.txt'), marque)
            return {}
        return f

    def sauver(self, garder=0, remplir=None, verifier=None, **kw):
        kw.setdefault('date', DEC_2026)
        return L.sauvegarder(self.base, 'config', garder, remplir or self.remplir(),
                             verifier or (lambda tmp, infos: None), **kw)


class TestNomsEtTri(unittest.TestCase):
    def test_nom(self):
        self.assertEqual(L.nom_sauvegarde(datetime.date(2026, 12, 6)), 'backup_12_2026')
        self.assertEqual(L.nom_sauvegarde(datetime.date(2027, 1, 31)), 'backup_01_2027')
        self.assertRegex(L.nom_sauvegarde(), r'^backup_\d{2}_\d{4}$')

    def test_motif_strict(self):
        for bon in ('backup_02_2025', 'backup_12_2026'):
            self.assertIsNotNone(L.cle_tri(bon), bon)
        for mauvais in ('backup_13_2026', 'backup_00_2026', 'backup_1_2026', 'backup_01_26',
                        'backup-06-12', 'backup_01_2026 ', 'Backup_01_2026', 'backup_01_2026.old',
                        'xbackup_01_2026', '.en_cours_backup_01_2026', 'backup_2026_01'):
            self.assertIsNone(L.cle_tri(mauvais), mauvais)

    def test_tri_annee_puis_mois(self):
        noms = ['backup_02_2025', 'backup_11_2025', 'backup_03_2026', 'backup_08_2026']
        self.assertEqual(L.trier_recents_d_abord(noms),
                         ['backup_08_2026', 'backup_03_2026', 'backup_11_2025', 'backup_02_2025'])

    def test_tri_a_cheval_sur_deux_annees(self):
        # par ordre alphabétique, backup_12_2025 passerait devant backup_01_2026 : ce serait faux
        noms = ['backup_12_2025', 'backup_01_2026', 'backup_11_2025', 'backup_02_2026']
        self.assertEqual(L.trier_recents_d_abord(noms),
                         ['backup_02_2026', 'backup_01_2026', 'backup_12_2025', 'backup_11_2025'])

    def test_rotation_garder_deux(self):
        noms = ['backup_12_2025', 'backup_01_2026', 'backup_11_2025', 'backup_02_2026']
        self.assertEqual(L.a_supprimer(noms, 2, 'backup_02_2026'), ['backup_12_2025', 'backup_11_2025'])

    def test_rotation_tout_garder(self):
        noms = ['backup_12_2025', 'backup_01_2026', 'backup_11_2025']
        self.assertEqual(L.a_supprimer(noms, 0, 'backup_01_2026'), [])

    def test_rotation_ne_supprime_jamais_le_mois_courant(self):
        # horloge fausse : le « mois courant » est le plus ancien, il reste quand même
        noms = ['backup_01_2027', 'backup_02_2027', 'backup_12_2026']
        self.assertEqual(L.a_supprimer(noms, 2, 'backup_12_2026'), [])
        self.assertEqual(L.a_supprimer(noms, 1, 'backup_12_2026'), ['backup_01_2027'])

    def test_rotation_ignore_les_autres_noms(self):
        noms = ['backup_12_2026', 'backup-06-12', 'photos', 'backup_11_2026', 'backup_10_2026']
        self.assertEqual(L.a_supprimer(noms, 1, 'backup_12_2026'), ['backup_11_2026', 'backup_10_2026'])

    def test_formats(self):
        self.assertEqual(L.format_taille(7 * 1024 * 1024), '7,0 Mo')
        self.assertEqual(L.format_duree(75), '1 min 15 s')


class TestSauvegarder(Base):
    def test_cree_le_dossier_du_mois(self):
        r = self.sauver()
        self.assertEqual(self.contenu(), ['backup_12_2026'])
        self.assertFalse(r['remplacee'])
        self.assertEqual(r['dossier'], os.path.join(self.racine, 'backup_12_2026'))

    def test_remplace_le_mois_courant(self):
        self.faux('backup_12_2026', 'backup_11_2026')
        ecrire(os.path.join(self.racine, 'backup_12_2026', 'vieux_seulement.txt'))
        r = self.sauver()
        self.assertTrue(r['remplacee'])
        self.assertEqual(self.contenu(), ['backup_11_2026', 'backup_12_2026'])
        self.assertEqual(os.listdir(os.path.join(self.racine, 'backup_12_2026')), ['fichier.txt'])
        with open(os.path.join(self.racine, 'backup_12_2026', 'fichier.txt'), 'rb') as f:
            self.assertEqual(f.read(), b'nouveau')

    def test_echec_ecriture_ne_supprime_rien(self):
        self.faux('backup_12_2026', 'backup_11_2026', 'backup_10_2026', 'backup_09_2026')

        def casse(tmp):
            ecrire(os.path.join(tmp, 'moitie.txt'))
            raise OSError(28, 'No space left on device')
        with self.assertRaises(OSError):
            self.sauver(garder=2, remplir=casse)
        self.assertEqual(self.contenu(), ['backup_09_2026', 'backup_10_2026', 'backup_11_2026', 'backup_12_2026'])
        with open(os.path.join(self.racine, 'backup_12_2026', 'fichier.txt'), 'rb') as f:
            self.assertEqual(f.read(), b'backup_12_2026')  # l'ancienne du mois est intacte

    def test_echec_verification_ne_supprime_rien(self):
        self.faux('backup_12_2026', 'backup_10_2026', 'backup_09_2026')

        def refuse(tmp, infos):
            raise L.ErreurSauvegarde('mauvaise')
        with self.assertRaises(L.ErreurSauvegarde):
            self.sauver(garder=1, verifier=refuse)
        self.assertEqual(self.contenu(), ['backup_09_2026', 'backup_10_2026', 'backup_12_2026'])

    def test_annulation_ne_supprime_rien(self):
        self.faux('backup_12_2026', 'backup_10_2026')

        def annule(tmp):
            raise L.Annulation()
        with self.assertRaises(L.Annulation):
            self.sauver(garder=1, remplir=annule)
        self.assertEqual(self.contenu(), ['backup_10_2026', 'backup_12_2026'])

    def test_rotation_apres_succes(self):
        self.faux('backup_12_2025', 'backup_01_2026', 'backup_11_2025', 'backup_08_2026')
        os.makedirs(os.path.join(self.racine, 'backup-06-12'))
        os.makedirs(os.path.join(self.racine, 'autre dossier'))
        ecrire(os.path.join(self.racine, 'backup_01_2020'))  # un FICHIER, pas un dossier : ignoré
        r = self.sauver(garder=2)
        self.assertEqual(r['supprimees'], ['backup_01_2026', 'backup_12_2025', 'backup_11_2025'])
        self.assertEqual(self.contenu(),
                         ['autre dossier', 'backup-06-12', 'backup_01_2020', 'backup_08_2026', 'backup_12_2026'])

    def test_tout_garder(self):
        self.faux('backup_12_2025', 'backup_01_2026', 'backup_11_2025')
        r = self.sauver(garder=0)
        self.assertEqual(r['supprimees'], [])
        self.assertEqual(len(self.contenu()), 4)

    def test_disque_non_monte(self):
        with self.assertRaises(L.NonMonte):
            L.sauvegarder(os.path.join(self.tmp, 'absent'), 'config', 0, self.remplir(), lambda t, i: None)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'absent')))  # rien n'est créé

    def test_simulation_n_ecrit_rien(self):
        self.faux('backup_12_2026', 'backup_11_2026', 'backup_10_2026')
        lignes = []

        def interdit(*a):
            raise AssertionError('la simulation ne doit rien écrire')
        r = self.sauver(garder=2, remplir=interdit, verifier=interdit, simulation=True, journal=lignes.append)
        self.assertEqual(r['supprimees'], ['backup_10_2026'])
        self.assertTrue(r['remplacee'])
        self.assertEqual(self.contenu(), ['backup_10_2026', 'backup_11_2026', 'backup_12_2026'])
        self.assertTrue(any('supprimerait' in x and 'backup_10_2026' in x for x in lignes))

    def test_simulation_sans_dossier_ne_cree_rien(self):
        self.sauver(simulation=True)
        self.assertFalse(os.path.exists(self.racine))

    def test_pas_assez_de_place(self):
        self.faux('backup_11_2026')
        with self.assertRaises(L.ErreurSauvegarde) as cm:
            self.sauver(garder=1, besoin_octets=10 ** 18)
        self.assertIn('Pas assez de place', str(cm.exception))
        self.assertEqual(self.contenu(), ['backup_11_2026'])

    def test_reparation_ancienne_sans_final(self):
        # plantage entre les deux renommages : l'ancienne du mois est remise en place
        self.faux('.ancienne_backup_11_2026', '.en_cours_backup_11_2026')
        L.reparer(self.racine)
        self.assertEqual(self.contenu(), ['backup_11_2026'])
        with open(os.path.join(self.racine, 'backup_11_2026', 'fichier.txt'), 'rb') as f:
            self.assertEqual(f.read(), b'.ancienne_backup_11_2026')

    def test_reparation_ancienne_avec_final(self):
        self.faux('.ancienne_backup_11_2026', 'backup_11_2026', '.en_cours_backup_12_2026', '.autre')
        L.reparer(self.racine)
        self.assertEqual(self.contenu(), ['.autre', 'backup_11_2026'])

    def test_garde_refuse_les_autres_dossiers(self):
        ailleurs = os.path.join(self.tmp, 'ailleurs')
        self.faux('backup_11_2026', racine=ailleurs)
        with self.assertRaises(L.ErreurSauvegarde):
            L.supprimer_sauvegarde(ailleurs, 'backup_11_2026')  # pas un dossier de sauvegarde du module
        self.faux('photos')
        for nom in ('photos', '..', 'backup_11_2026\\..', '.en_cours_photos'):
            with self.assertRaises(L.ErreurSauvegarde):
                L.supprimer_sauvegarde(self.racine, nom)
        self.assertTrue(os.path.isdir(os.path.join(ailleurs, 'backup_11_2026')))
        self.assertTrue(os.path.isdir(os.path.join(self.racine, 'photos')))


class TestPlusieursDisques(Base):
    def disques(self):
        self.base2 = os.path.join(self.tmp, 'disque2', 'Sauvegardes')
        os.makedirs(self.base2)
        return [{'nom': 'Data', 'dossier': self.base, 'garder': 0},
                {'nom': 'Backup', 'dossier': self.base2, 'garder': 2}]

    def lancer(self, disques, remplir=None, **kw):
        kw.setdefault('date', DEC_2026)
        return L.lancer_sur_disques(disques, 'config', remplir or (lambda tmp, d: self.remplir()(tmp)),
                                    lambda tmp, infos: None, **kw)

    def test_deux_disques_rotation_seulement_sur_backup(self):
        d = self.disques()
        r2 = os.path.join(self.base2, L.SOUS_DOSSIER_CONFIG)
        self.faux('backup_10_2026', 'backup_09_2026', 'backup_08_2026')
        self.faux('backup_10_2026', 'backup_09_2026', 'backup_08_2026', racine=r2)
        res = self.lancer(d)
        self.assertEqual([r['statut'] for r in res], ['ok', 'ok'])
        self.assertEqual(len(self.contenu()), 4)                       # Data garde tout
        self.assertEqual(self.contenu(r2), ['backup_10_2026', 'backup_12_2026'])
        self.assertEqual(res[1]['supprimees'], ['backup_09_2026', 'backup_08_2026'])
        niveau, titre, lignes = L.texte_resume(res, 'config')
        self.assertEqual(niveau, 'ok')
        self.assertIn('Backup : supprimée : backup_09_2026', lignes)

    def test_un_disque_non_monte_l_autre_continue(self):
        d = self.disques()
        d[1]['dossier'] = os.path.join(self.tmp, 'K', 'Sauvegardes')
        res = self.lancer(d)
        self.assertEqual([r['statut'] for r in res], ['ok', 'non_monte'])
        niveau, titre, lignes = L.texte_resume(res, 'config')
        self.assertEqual(niveau, 'attention')
        self.assertTrue(any(x.startswith('Backup : non monté') for x in lignes))

    def test_erreur_sur_un_disque_l_autre_continue(self):
        d = self.disques()
        self.faux('backup_11_2026', 'backup_10_2026')

        def remplir(tmp, disque):
            if disque['nom'] == 'Data':
                raise OSError(28, 'No space left on device')
            return self.remplir()(tmp)
        res = self.lancer(d, remplir)
        self.assertEqual([r['statut'] for r in res], ['erreur', 'ok'])
        self.assertIn('Disque plein', res[0]['message'])
        self.assertEqual(self.contenu(), ['backup_10_2026', 'backup_11_2026'])

    def test_disque_retire_pendant_la_copie(self):
        d = self.disques()

        def remplir(tmp, disque):
            if disque['nom'] == 'Data':
                os.rename(os.path.dirname(self.base), os.path.join(self.tmp, 'ejecte'))
                raise FileNotFoundError(2, 'chemin introuvable')
            return self.remplir()(tmp)
        res = self.lancer(d, remplir)
        self.assertEqual([r['statut'] for r in res], ['erreur', 'ok'])
        self.assertIn('plus accessible', res[0]['message'])

    def test_annulation_arrete_tout(self):
        d = self.disques()
        abort = threading.Event()

        def remplir(tmp, disque):
            abort.set()
            raise L.Annulation()
        res = self.lancer(d, remplir, abort=abort)
        self.assertEqual([r['statut'] for r in res], ['annule', 'annule'])
        self.assertEqual(self.contenu(os.path.join(self.base2)), [])
        niveau, titre, lignes = L.texte_resume(res, 'config')
        self.assertEqual(niveau, 'attention')
        self.assertIn('annulé', titre)

    def test_simulation(self):
        res = self.lancer(self.disques(), simulation=True)
        self.assertEqual([r['statut'] for r in res], ['simulation', 'simulation'])
        self.assertIn('SIMULATION', L.texte_resume(res, 'config', simulation=True)[1])
        self.assertEqual(self.contenu(self.base), [])


class TestCopieConfig(Base):
    def source(self):
        src = os.path.join(self.tmp, 'calibre')
        ecrire(os.path.join(src, 'gui.json'), b'{}' * 10)
        ecrire(os.path.join(src, 'plugins', 'Count Pages.zip'), b'z' * 1000)
        ecrire(os.path.join(src, 'plugins', 'caches', 'garde.txt'), b'ok')   # pas au premier niveau : gardé
        ecrire(os.path.join(src, 'caches', 'gros.bin'), b'c' * 5000)
        ecrire(os.path.join(src, 'Caches2', 'a.txt'), b'a')
        os.makedirs(os.path.join(src, 'vide'))
        return src

    def test_copie_sans_caches_et_verification(self):
        src, dest = self.source(), os.path.join(self.tmp, 'dest')
        os.makedirs(dest)
        infos = L.copier_config(src, dest)
        self.assertEqual(sorted(os.listdir(dest)), ['Caches2', 'gui.json', 'plugins', 'vide'])
        v = L.verifier_copie(dest, infos)
        self.assertEqual(v, {'nb_fichiers': 4, 'octets': 20 + 1000 + 2 + 1})

    def test_verification_detecte_les_problemes(self):
        src, dest = self.source(), os.path.join(self.tmp, 'dest')
        os.makedirs(dest)
        infos = L.copier_config(src, dest)
        ecrire(os.path.join(dest, 'gui.json'), b'{}')
        with self.assertRaises(L.ErreurSauvegarde):
            L.verifier_copie(dest, infos)
        os.remove(os.path.join(dest, 'gui.json'))
        with self.assertRaises(L.ErreurSauvegarde):
            L.verifier_copie(dest, infos)

    def test_annulation(self):
        src, dest = self.source(), os.path.join(self.tmp, 'dest')
        os.makedirs(dest)
        abort = threading.Event()
        abort.set()
        with self.assertRaises(L.Annulation):
            L.copier_config(src, dest, abort=abort)

    def test_bout_en_bout(self):
        src = self.source()
        self.faux('backup_12_2026')
        res = L.lancer_sur_disques(
            [{'nom': 'Data', 'dossier': self.base, 'garder': 0}], 'config',
            lambda tmp, d: L.copier_config(src, tmp), L.verifier_copie, date=DEC_2026)
        self.assertEqual(res[0]['statut'], 'ok', res[0]['detail'])
        self.assertEqual(res[0]['nb_fichiers'], 4)
        self.assertTrue(res[0]['remplacee'])
        self.assertEqual(sorted(os.listdir(os.path.join(self.racine, 'backup_12_2026'))),
                         ['Caches2', 'gui.json', 'plugins', 'vide'])


class TestVerifierExport(Base):
    '''Fabrique de vrais exports avec la classe Exporter de Calibre (petites parties).'''

    def exporter(self, taille_partie=4096):
        try:
            from calibre.utils.exim import Exporter
        except ImportError:
            self.skipTest('Calibre absent : lancer avec calibre-debug -e')
        import io
        d = os.path.join(self.tmp, 'export')
        os.makedirs(d)
        e = Exporter(d, part_size=taille_partie)
        for i in range(12):
            e.add_file(io.BytesIO(bytes([65 + i]) * (1500 + 100 * i)), f'fichier{i}')
        e.add_file(io.BytesIO(b''), 'vide')
        e.metadata['libraries'] = {os.path.normcase(os.path.abspath('C:/biblio')): 1}
        e.metadata['config_dir'] = [['x', 'gui.json']]
        e.commit()
        return d

    def test_export_valide(self):
        d = self.exporter()
        v = L.verifier_export(d, approfondi=True, bibliotheques_attendues=['C:/biblio'])
        self.assertGreater(v['nb_fichiers'], 3)
        self.assertEqual(v['nb_fichiers_index'], 13)
        self.assertEqual(v['octets'], sum(os.path.getsize(os.path.join(d, f)) for f in os.listdir(d)))
        # l'importeur de Calibre accepte aussi cet export
        from calibre.utils.exim import Importer
        self.assertEqual(len(Importer(d).file_metadata), 13)

    def test_une_seule_partie_de_donnees(self):
        L.verifier_export(self.exporter(taille_partie=1 << 30), approfondi=True)

    def test_partie_manquante(self):
        d = self.exporter()
        os.remove(os.path.join(d, 'part-0002.calibre-data'))
        with self.assertRaises(L.ErreurSauvegarde):
            L.verifier_export(d)

    def test_derniere_partie_manquante(self):
        d = self.exporter()
        os.remove(os.path.join(d, sorted(os.listdir(d))[-1]))
        with self.assertRaises(L.ErreurSauvegarde):
            L.verifier_export(d)

    def test_export_interrompu_sans_index(self):
        d = self.exporter()
        dernier = os.path.join(d, sorted(os.listdir(d))[-1])
        with open(dernier, 'r+b') as f:
            f.truncate(os.path.getsize(dernier) - 40)
        with self.assertRaises(L.ErreurSauvegarde):
            L.verifier_export(d)

    def test_partie_tronquee(self):
        d = self.exporter()
        p = os.path.join(d, 'part-0003.calibre-data')
        with open(p, 'rb') as f:
            brut = f.read()
        with open(p, 'wb') as f:
            f.write(brut[:1000] + brut[-L.TAILLE_FIN:])   # données perdues, fin de partie intacte
        with self.assertRaises(L.ErreurSauvegarde):
            L.verifier_export(d)

    def test_fichier_etranger(self):
        d = self.exporter()
        ecrire(os.path.join(d, 'part-0001 (1).calibre-data'))
        with self.assertRaises(L.ErreurSauvegarde):
            L.verifier_export(d)

    def test_mauvaises_bibliotheques(self):
        with self.assertRaises(L.ErreurSauvegarde):
            L.verifier_export(self.exporter(), bibliotheques_attendues=['C:/autre'])

    def test_octet_abime_vu_par_la_relecture_complete(self):
        d = self.exporter()
        p = os.path.join(d, 'part-0002.calibre-data')
        with open(p, 'r+b') as f:
            f.seek(100)
            f.write(b'\x00')
        L.verifier_export(d)                       # la vérification rapide ne lit pas tout
        with self.assertRaises(L.ErreurSauvegarde):
            L.verifier_export(d, approfondi=True)  # la relecture complète le voit


class TestRestauration(Base):
    def preparer(self):
        import json
        self.cfg = os.path.join(self.tmp, 'calibre')          # configuration « actuelle »
        self.sauv = os.path.join(self.racine, 'backup_11_2026')  # sauvegarde à restaurer
        zips = os.path.join(self.cfg, 'plugins')
        actuel = {'plugins': {'Sauvegarder': os.path.join(zips, 'Sauvegarder.zip'),
                              'Count Pages': os.path.join(zips, 'Count Pages.zip')},
                  'disabled_plugins': {'__class__': 'set', '__value__': []}}
        ecrire(os.path.join(self.cfg, 'customize.py.json'), json.dumps(actuel).encode())
        ecrire(os.path.join(self.cfg, 'gui.json'), b'{"actuel": 1}')
        ecrire(os.path.join(self.cfg, 'global.py.json'), b'{"library_path": "ICI"}')
        ecrire(os.path.join(zips, 'Sauvegarder.zip'), b'module actuel')
        ecrire(os.path.join(zips, 'Sauvegarder.json'), b'reglages actuels')
        ecrire(os.path.join(zips, 'Count Pages.zip'), b'CP actuel')
        ecrire(os.path.join(self.cfg, 'caches', 'c.bin'), b'cache')
        ancien = {'plugins': {'Count Pages': 'D:\\AutrePC\\calibre\\plugins\\Count Pages.zip',
                              'FanFicFare': 'D:\\AutrePC\\calibre\\plugins\\FanFicFare.zip'},
                  'disabled_plugins': {'__class__': 'set', '__value__': ['Sauvegarder']}}
        ecrire(os.path.join(self.sauv, 'customize.py.json'), json.dumps(ancien).encode())
        ecrire(os.path.join(self.sauv, 'gui.json'), b'{"ancien": 1, "barres": []}')
        ecrire(os.path.join(self.sauv, 'global.py.json'), b'{"library_path": "AILLEURS"}')
        ecrire(os.path.join(self.sauv, 'tweaks.json'), b'{}')
        ecrire(os.path.join(self.sauv, 'tb_icons', 'pov.png'), b'png')
        ecrire(os.path.join(self.sauv, 'plugins', 'Sauvegarder.zip'), b'vieux module')
        ecrire(os.path.join(self.sauv, 'plugins', 'Sauvegarder.json'), b'vieux reglages')
        ecrire(os.path.join(self.sauv, 'plugins', 'Count Pages.zip'), b'CP ancien')
        ecrire(os.path.join(self.sauv, 'plugins', 'FanFicFare.zip'), b'FFF')
        self.secu = os.path.join(self.tmp, 'calibre_avant_restauration_x')

    def lire(self, *rel):
        with open(os.path.join(self.cfg, *rel), 'rb') as f:
            return f.read()

    def test_categories(self):
        for rel, cat in (('plugins\\FanFicFare.zip', 'modules'), ('customize.py.json', 'modules'),
                         ('gui.json', 'presentation'), ('tb_icons\\pov.png', 'icones'),
                         ('global.py.json', 'global'), ('tweaks.json', 'autres'),
                         ('conversion\\page_setup.py', 'autres'), ('viewer\\x.json', 'autres')):
            self.assertEqual(L.categorie_config(rel), cat, rel)
        self.assertNotIn('global', L.CATEGORIES_PAR_DEFAUT)

    def test_plan_protege_le_module_et_global(self):
        self.preparer()
        plan = L.plan_restauration(self.sauv, L.CATEGORIES_PAR_DEFAUT)
        tout = sorted(x.replace('\\', '/') for v in plan.values() for x in v)
        self.assertEqual(tout, ['customize.py.json', 'gui.json', 'plugins/Count Pages.zip',
                                'plugins/FanFicFare.zip', 'tb_icons/pov.png', 'tweaks.json'])
        self.assertEqual(L.plan_restauration(self.sauv, ['global']), {'global': ['global.py.json']})

    def test_sauvegardes_disponibles(self):
        self.preparer()
        self.faux('backup_12_2025', 'backup_01_2026')
        dispo = L.sauvegardes_config_disponibles([{'nom': 'Data', 'dossier': self.base},
                                                  {'nom': 'Backup', 'dossier': os.path.join(self.tmp, 'absent')}])
        self.assertEqual([(a, b) for a, b, c in dispo],
                         [('Data', 'backup_11_2026'), ('Data', 'backup_01_2026'), ('Data', 'backup_12_2025')])

    def test_restauration(self):
        import json
        self.preparer()
        fichiers = [x for v in L.plan_restauration(self.sauv, L.CATEGORIES_PAR_DEFAUT).values() for x in v]
        r = L.restaurer_config(self.sauv, self.cfg, fichiers, self.secu)
        self.assertEqual(r['nb_fichiers'], 6)
        self.assertEqual(self.lire('gui.json'), b'{"ancien": 1, "barres": []}')
        self.assertEqual(self.lire('plugins', 'Count Pages.zip'), b'CP ancien')
        self.assertEqual(self.lire('plugins', 'FanFicFare.zip'), b'FFF')
        # jamais remplacés : le module, ses réglages, global.py.json (non coché)
        self.assertEqual(self.lire('plugins', 'Sauvegarder.zip'), b'module actuel')
        self.assertEqual(self.lire('plugins', 'Sauvegarder.json'), b'reglages actuels')
        self.assertEqual(self.lire('global.py.json'), b'{"library_path": "ICI"}')
        # customize.py.json : le module reste inscrit et activé, les chemins pointent ici
        c = json.loads(self.lire('customize.py.json'))
        zips = os.path.join(self.cfg, 'plugins')
        self.assertEqual(c['plugins'], {'Sauvegarder': os.path.join(zips, 'Sauvegarder.zip'),
                                        'Count Pages': os.path.join(zips, 'Count Pages.zip'),
                                        'FanFicFare': os.path.join(zips, 'FanFicFare.zip')})
        self.assertEqual(c['disabled_plugins']['__value__'], [])
        # la copie de sécurité contient l'état d'avant, sans caches
        with open(os.path.join(self.secu, 'gui.json'), 'rb') as f:
            self.assertEqual(f.read(), b'{"actuel": 1}')
        self.assertFalse(os.path.exists(os.path.join(self.secu, 'caches')))

    def test_fichier_absent_rien_n_est_modifie(self):
        self.preparer()
        with self.assertRaises(L.ErreurSauvegarde):
            L.restaurer_config(self.sauv, self.cfg, ['gui.json', 'absent.json'], self.secu)
        self.assertEqual(self.lire('gui.json'), b'{"actuel": 1}')
        self.assertFalse(os.path.exists(self.secu))

    def test_erreur_en_cours_de_route_remet_tout_comme_avant(self):
        self.preparer()
        avant_customize = self.lire('customize.py.json')
        # customize.py.json illisible dans la sauvegarde : l'erreur arrive après la copie de gui.json et d'une icône
        ecrire(os.path.join(self.sauv, 'customize.py.json'), b'{ pas du json')
        with self.assertRaises(L.ErreurSauvegarde) as cm:
            L.restaurer_config(self.sauv, self.cfg, ['gui.json', 'tb_icons\\pov.png', 'customize.py.json'], self.secu)
        self.assertIn('remise comme avant', str(cm.exception))
        self.assertEqual(self.lire('gui.json'), b'{"actuel": 1}')
        self.assertEqual(self.lire('customize.py.json'), avant_customize)
        self.assertFalse(os.path.exists(os.path.join(self.cfg, 'tb_icons', 'pov.png')))  # n'existait pas avant


# calibre-debug -e exécute ce fichier sans que __name__ vaille forcément '__main__'
suite = unittest.TestSuite(
    unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in list(globals().values())
    if isinstance(c, type) and issubclass(c, unittest.TestCase) and c is not Base)
resultat = unittest.TextTestRunner(verbosity=1).run(suite)
if not resultat.wasSuccessful():
    raise SystemExit(1)
