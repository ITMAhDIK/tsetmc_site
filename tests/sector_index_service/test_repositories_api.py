from fastapi.testclient import TestClient
from sector_index_service.models.index import IndexDefinition,IndexVariant,IndexValue
from sector_index_service.models.constituent import Constituent
from sector_index_service.repositories.index_repository import IndexRepository
from sector_index_service.repositories.constituent_repository import ConstituentRepository
from sector_index_service.jobs.historical_backfill import run_historical_backfill
from sector_index_service.engine.index_calculator import PriceObservation
import sector_index_service.api as api

def test_repositories_are_idempotent(tmp_path):
 p=str(tmp_path/"i.sqlite"); ir=IndexRepository(p); cr=ConstituentRepository(p)
 d=IndexDefinition("G1:sector_cap_price","G1",IndexVariant.SECTOR_CAP_PRICE)
 ir.save_definition(d);ir.save_definition(d);cr.save(Constituent("A","G1","2026-01-01"));cr.save(Constituent("A","G1","2026-01-01"))
 row=IndexValue(d.index_id,"2026-01-01",1000,None,1,1000,1);ir.save_values([row,row])
 assert len(ir.history(d.index_id))==1 and len(cr.list("G1","2026-01-02"))==1
def test_backfill_persists_all_four_series(tmp_path):
 repo=IndexRepository(str(tmp_path/"backfill.sqlite"));obs=[PriceObservation("2026-01-01","A",100,1000,"G1"),PriceObservation("2026-01-02","A",105,1000,"G1")]
 result=run_historical_backfill(repo,"G1",obs,[Constituent("A","G1","2026-01-01")],base_date="2026-01-01")
 assert result["status"]=="success" and len(repo.definitions("G1"))==4
 assert all(len(repo.history(f"G1:{v.value}"))==2 for v in IndexVariant)
def test_api_read_endpoints(tmp_path,monkeypatch):
 p=str(tmp_path/"api.sqlite");repo=IndexRepository(p);monkeypatch.setattr(api,"DB_PATH",p)
 d=IndexDefinition("G1:sector_cap_price","G1",IndexVariant.SECTOR_CAP_PRICE);repo.save_definition(d);repo.save_values([IndexValue(d.index_id,"2026-01-01",1000,None,1,1000,1)])
 client=TestClient(api.app)
 assert client.get("/healthz").status_code==200
 assert client.get("/api/v1/sector-indices").json()["indices"][0]["index_id"]==d.index_id
 assert client.get(f"/api/v1/sector-indices/{d.index_id}/history").json()["history"][0]["value"]==1000


def test_readonly_repositories_do_not_initialize_or_write(tmp_path):
 import pytest
 path=str(tmp_path/"readonly.sqlite")
 writer=IndexRepository(path)
 definition=IndexDefinition("G1:sector_cap_price","G1",IndexVariant.SECTOR_CAP_PRICE)
 writer.save_definition(definition)
 reader=IndexRepository(path,initialize=False,readonly=True)
 assert reader.definitions("G1")[0]["index_id"]==definition.index_id
 with pytest.raises(PermissionError):reader.save_definition(definition)
 const_writer=ConstituentRepository(path)
 const_writer.save(Constituent("A","G1","2026-01-01"))
 const_reader=ConstituentRepository(path,initialize=False,readonly=True)
 assert len(const_reader.list("G1"))==1
 with pytest.raises(PermissionError):const_reader.save(Constituent("B","G1","2026-01-01"))
