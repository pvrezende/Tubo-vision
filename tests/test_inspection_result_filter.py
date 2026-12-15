import unittest
from datetime import datetime
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from fastapi import HTTPException
from app.models import Inspection
from app.routes import inspection_pages

class ResultFilterTests(unittest.TestCase):
    def setUp(self):
        self.engine=create_engine('sqlite://')
        Inspection.__table__.create(self.engine)
        self.db=Session(self.engine)
        for i,(side,result,visual) in enumerate([('A','APROVADO',None),('B','REPROVADO',None),('B','APROVADO','REPROVADO'),('A','REPROVADO','APROVADO')]):
            self.db.add(Inspection(item_id=str(i),timestamp_fim=datetime(2026,10,20,9,i),turno='1',resultado=result,capilar_result=visual,model_name='2517',side=side))
        self.db.commit()
    def tearDown(self):
        self.db.close();self.engine.dispose()
    def page(self,**kw):
        args=dict(date_str='2026-10-20',page=1,page_size=1,model='2517',side=None,turno='1',reset_after=None,db=self.db)
        args.update(kw);return inspection_pages(**args)
    def test_filter_precedes_count_and_pagination(self):
        r=self.page(result='REPROVADO')
        self.assertEqual((r['total'],r['pages']),(2,2))
        self.assertEqual(r['items'][0].item_id,'2')
        self.assertEqual(r['sides'][0]['side'],'B')
        self.assertEqual(self.page(result='REPROVADO',page=2)['items'][0].item_id,'1')
    def test_result_combines_with_side_and_empty_pages(self):
        self.assertEqual(self.page(result='APROVADO',side='A')['total'],2)
        r=self.page(result='REPROVADO',side='A',page=8)
        self.assertEqual((r['total'],r['pages'],r['page']),(0,1,1))
        self.assertEqual(self.page()['total'],4)
    def test_invalid_result_rejected(self):
        with self.assertRaises(HTTPException):self.page(result='INVALIDO')
if __name__=='__main__':unittest.main()
