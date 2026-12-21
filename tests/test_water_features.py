import pytest
from src.geodata.water_features import is_watercourse, is_water_area, water_width, water_area_triangles
from test_geodata_visual_overlays import _service, _World, _Provider


def feature(kind,properties,coordinates=None):
    return {'geometry':{'type':kind,'coordinates':coordinates or []},'properties':properties}


def test_watercourses_include_real_berlin_rwseggeom_but_exclude_flood_boundaries():
    assert is_watercourse(feature('MultiLineString',{'TEMPLATE':'Rwseggeom','vecto_Name':'Spree'}))
    assert is_watercourse(feature('LineString',{'TEMPLATE':'Watercourse'}))
    assert not is_watercourse(feature('MultiLineString',{'TEMPLATE':'FloodHazard'}))
    assert not is_watercourse(feature('Polygon',{'TEMPLATE':'Watercourse'}))


def test_only_explicitly_classified_parcels_become_water():
    assert not is_water_area(feature('MultiPolygon',{'BEZEICH':'AX_Flurstueck','NAMGEM':'Berlin'}))
    assert not is_water_area(feature('Polygon',{'nutzung':'Überschwemmungsgebiet'}))
    assert is_water_area(feature('Polygon',{'BEZEICH':'AX_Fliessgewaesser'}))
    assert water_width(feature('LineString',{'breite':'12,5 m'}),6)==(12.5,'source-attribute')
    assert water_width(feature('LineString',{'width':'NaN'}),6)==(6,'estimated-centerline-width')


def test_water_polygon_clipping_preserves_islands():
    from shapely.geometry import Polygon
    outer=[[0,0],[10,0],[10,10],[0,10],[0,0]]
    hole=[[3,3],[7,3],[7,7],[3,7],[3,3]]
    triangles=water_area_triangles(feature('Polygon',{'natural':'water'},[outer,hole]),lambda x,z:(x,z),(0,0,5,10))
    assert sum(Polygon(t).area for t in triangles)==pytest.approx(42)
    assert all(not Polygon(t).contains(Polygon(hole).representative_point()) for t in triangles)


def test_chunk_contract_transports_width_and_never_renders_flood_extent_as_water():
    service=_service()
    class Wfs:
        def feature_collection(self,definition,bbox):
            if definition.dataset_id!='hochwassergefahren': return {'features':[]}
            coordinates=[[[13.,52.00008],[13.00016,52.00008]]]
            return {'features':[feature('MultiLineString',{'TEMPLATE':'Rwseggeom','width_m':24},coordinates),
                feature('MultiLineString',{'TEMPLATE':'FloodHazard'},coordinates)]}
    service.wfs=Wfs()
    result=service.chunk_contract(world=_World(),provider=_Provider(),chunk_x=0,chunk_z=0,chunk_size=16)
    assert len(result['items'])==1
    item=result['items'][0]
    assert item['id']=='watercourses'
    assert item['renderMode']=='water-polygons'
    assert item['geometry']['type']=='Triangles'
    assert len(item['geometry']['heightSamples'])==len(item['geometry']['coordinates'])>0
    assert item['source']['widthSources']==['source-attribute']
    assert item['stats']['featureCount']==1


def test_parcel_banks_bound_the_estimated_corridor_without_filling_an_entire_parcel():
    from src.geodata.water_features import parcel_width_estimator
    parcel=feature('Polygon',{'BEZEICH':'AX_Flurstueck'},[[[-10,-30],[10,-30],[10,30],[-10,30],[-10,-30]]])
    estimate=parcel_width_estimator([parcel],lambda x,z:(x,z))
    assert estimate((0,-5),(0,5),6)==(20,'parcel-cross-section-estimate')
    assert estimate((2,-5),(2,5),6)==(16,'parcel-cross-section-estimate')
    assert estimate((10,-5),(10,5),6)==(6,'estimated-centerline-width')
    assert estimate((20,-5),(20,5),6)==(6,'estimated-centerline-width')
    assert not is_water_area(parcel)
