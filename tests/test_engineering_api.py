"""Run inside API runtime; uses isolated in-memory SQLite, never production DB."""
import unittest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from fastapi import HTTPException
from app.models import OeeRegistry, OeeRevision
from app.engineering import EngineeringChange, save_engineering, registry_data

class EngineeringTests(unittest.TestCase):
    def setUp(self):
        self.engine=create_engine('sqlite://')
        OeeRegistry.__table__.create(self.engine)
        OeeRevision.__table__.create(self.engine)
        self.db=Session(self.engine)
        self.db.add(OeeRegistry(id=1,revision=0,payload='{}'));self.db.commit()

    def tearDown(self):
        self.db.close();self.engine.dispose()

    def save(self,**kw):
        data=dict(revision=registry_data(self.db)['revision'],kind='plan',model='M',responsible='Teste',note='Validação',password='123',password_confirmation='123',side='A',start='2026-10-05T07:00',end='2026-10-05T08:00',target=100,cycle_seconds=10)
        data.update(kw)
        return save_engineering(EngineeringChange(**data),self.db)

    def test_model_updates_preserve_plan_cycle_and_revisions(self):
        self.save(kind='model',cycle_seconds=10)
        self.save(cycle_seconds=None)
        result=self.save(kind='model',cycle_seconds=20)
        self.assertEqual(result['plans'][0]['cycle_seconds'],10)
        self.assertEqual(result['models']['M']['cycle_seconds'],20)
        self.assertEqual(self.db.query(OeeRevision).count(),3)

    def test_same_side_overlap_rejected_other_side_allowed(self):
        self.save()
        with self.assertRaises(HTTPException) as cm:self.save(start='2026-10-05T07:30')
        self.assertEqual(cm.exception.status_code,409);self.db.rollback()
        self.assertEqual(len(self.save(side='B')['plans']),2)

    def test_stale_revision_rejected(self):
        self.save()
        with self.assertRaises(HTTPException) as cm:self.save(revision=0,side='B')
        self.assertEqual(cm.exception.status_code,409)

    def test_cancellation_preserves_history_and_allows_replacement(self):
        p=self.save()['plans'][0]
        self.save(id=p['id'],active=False)
        data=self.save()
        self.assertEqual(len(data['plans']),2)
        self.assertFalse(data['plans'][0]['active'])

    def test_overnight_overlap_and_invalid_times(self):
        self.save(start='2026-10-05T23:27',end='2026-10-06T07:00')
        with self.assertRaises(HTTPException):self.save(start='2026-10-06T06:00',end='2026-10-06T08:00')
        self.db.rollback()
        with self.assertRaises(HTTPException):self.save(end='2026-10-05T06:00')

    def test_wrong_password_cannot_edit_or_delete(self):
        p=self.save()['plans'][0]
        for action in ('save','delete'):
            with self.assertRaises(HTTPException) as cm:self.save(id=p['id'],password='errada',action=action)
            self.assertEqual(cm.exception.status_code,403);self.db.rollback()
        self.assertEqual(registry_data(self.db)['revision'],1)

    def test_new_password_confirmation_required(self):
        with self.assertRaises(HTTPException):self.save(password_confirmation='outra')
        self.assertEqual(registry_data(self.db)['revision'],0)

    def test_rotation_and_soft_delete_keep_history_without_exposing_secrets(self):
        import json
        from app.engineering import get_revision
        self.save(kind='model')
        self.save(kind='model',new_password='nova',password_confirmation='nova')
        with self.assertRaises(HTTPException):self.save(kind='model',action='delete',password='123')
        self.db.rollback()
        d=self.save(kind='model',action='delete',password='nova')
        self.assertTrue(d['models']['M']['deleted'])
        self.assertNotIn('_credentials',json.dumps(d))
        self.assertNotIn('_credentials',json.dumps(get_revision(2,self.db),default=str))
        self.assertEqual(self.db.query(OeeRevision).count(),3)

    def test_legacy_records_accept_initial_password_only(self):
        import json
        row=self.db.get(OeeRegistry,1)
        row.payload=json.dumps({'models':{'M':{'model':'M','cycle_seconds':10}},'plans':[]});self.db.commit()
        with self.assertRaises(HTTPException):self.save(kind='model',password='errada')
        self.db.rollback()
        self.assertEqual(self.save(kind='model')['models']['M']['cycle_seconds'],10)

    def test_plan_delete_preserves_snapshot_and_requires_its_own_password(self):
        p=self.save(password='plano',password_confirmation='plano')['plans'][0]
        with self.assertRaises(HTTPException):self.save(id=p['id'],action='delete',password='123')
        self.db.rollback()
        d=self.save(id=p['id'],action='delete',password='plano')
        self.assertFalse(d['plans'][0]['active']);self.assertTrue(d['plans'][0]['deleted'])
        self.assertEqual(d['plans'][0]['target'],100)
        self.assertEqual(len(self.save()['plans']),2)

if __name__=='__main__': unittest.main()
