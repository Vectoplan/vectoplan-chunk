import pytest
from shapely.geometry import Polygon
from shapely.ops import unary_union
from src.geodata.river_geometry import build_rivers, river_triangles, bridge_decks


def feature(kind, coordinates, properties=None, identity='test'):
    return {'id':identity,'geometry':{'type':kind,'coordinates':coordinates},'properties':properties or {}}


def water(points=None, width=None):
    return feature('LineString',points or [[0,-200],[0,200]],{'waterway':'river',**({'width':width} if width else {})})


def parcel(y0,y1,half=30):
    return feature('Polygon',[[[-half,y0],[half,y0],[half,y1],[-half,y1],[-half,y0]]])


def model(features=None, parcels=None, bounds=(-256,-256,256,256)):
    return build_rivers(features or [water()],parcels or [],lambda x,z:(x,z),bounds)[0]


def test_road_parcel_gap_does_not_turn_broad_river_into_disconnected_discs():
    rivers=model(parcels=[parcel(-220,-12),parcel(12,220),parcel(-12,12,3)])
    river=rivers[0]
    assert all(w==pytest.approx(60) for s,w in zip(river.stations,river.widths) if 170<s<230)
    triangles,samples,sources=river_triangles(rivers,(-40,-32,40,32))
    shape=unary_union([Polygon(t) for t in triangles])
    assert shape.geom_type=='Polygon'
    assert shape.area==pytest.approx(60*64)
    assert shape.bounds==pytest.approx((-30,-32,30,32))
    assert len(samples)==len(triangles)
    assert sources==['parcel-profile-interpolation']


def test_neighboring_tiles_and_contexts_share_exact_profiles_and_sample_coordinates():
    parcels=[parcel(-250,20,25),parcel(20,300,35)]
    a=model(parcels=parcels,bounds=(-256,-256,256,256))
    b=model(parcels=parcels,bounds=(-256,-128,256,384))
    def seam(rivers,bounds):
        triangles,samples,_=river_triangles(rivers,bounds)
        return sorted(set((tuple(p),tuple(s)) for tri,ss in zip(triangles,samples) for p,s in zip(tri,ss) if p[1]==16))
    assert seam(a,(-40,0,40,16))==seam(b,(-40,16,40,32))


def test_river_bends_have_connected_strips_and_no_round_caps_at_clip_edges():
    rivers=model([water([[-80,0],[0,0],[40,40]],20)])
    triangles,_,_=river_triangles(rivers,(-16,-16,16,16))
    shape=unary_union([Polygon(t) for t in triangles])
    assert shape.geom_type=='Polygon'
    assert shape.bounds[0]==-16
    assert shape.area>400


def test_profile_positions_do_not_shift_when_more_upstream_features_enter_the_source_window():
    downstream=water([[0,-101],[0,200]])
    upstream=water([[0,-207],[0,-101]])
    parcels=[parcel(-250,20,25),parcel(20,300,35)]
    a=model([downstream],parcels)
    b=model([upstream,downstream],parcels)
    assert river_triangles(a,(-40,0,40,32))==river_triangles(b,(-40,0,40,32))


def test_bridge_is_rectangular_aligned_to_road_and_spans_the_water_banks():
    rivers=model([water(width=40)])
    road=feature('LineString',[[-80,-20],[80,20]],{'width':10},'road-1')
    decks,limited=bridge_decks([road,road],rivers,lambda x,z:(x,z),(-64,-64,64,64))
    assert not limited and len(decks)==1
    deck=decks[0]
    assert deck['width']==10 and deck['widthSource']=='source-attribute'
    assert deck['roadId']=='road-1'
    assert deck['classification']=='inferred-road-water-crossing'
    shape=Polygon(deck['corners'])
    assert shape.area==pytest.approx(10*((40**2+10**2)**.5+4),abs=.02)
    assert deck['abutments'][0][0]<-20 and deck['abutments'][1][0]>20
    assert abs((deck['abutments'][1][1]-deck['abutments'][0][1])/(deck['abutments'][1][0]-deck['abutments'][0][0])-.25)<1e-5


@pytest.mark.parametrize('road',[
    feature('LineString',[[0,-80],[0,80]]),  # parallel/coincident
    feature('LineString',[[-80,0],[80,0]],{'tunnel':'yes'}),
    feature('LineString',[[-80,0],[80,0]],{'route':'ferry'}),
    feature('LineString',[[-80,0],[80,0]],{'ford':'yes'}),
    feature('LineString',[[-80,0],[0,0]]),  # touches the axis but doesn't cross
])
def test_parallel_tunnel_ferry_ford_and_touching_roads_are_not_bridges(road):
    assert bridge_decks([road],model([water(width=40)]),lambda x,z:(x,z),(-64,-64,64,64))[0]==[]


def test_bridge_id_and_extent_are_identical_in_adjacent_tiles():
    rivers=model([water(width=40)])
    roads=[feature('LineString',[[-80,8],[80,8]])]
    a=bridge_decks(roads,rivers,lambda x,z:(x,z),(-16,0,0,16))[0]
    b=bridge_decks(roads,rivers,lambda x,z:(x,z),(0,0,16,16))[0]
    assert a==b and len(a)==1


def test_chunk_contract_fetches_a_halo_and_reuses_sources_for_water_and_bridges():
    from tests.test_geodata_visual_overlays import _service,_World,_Provider
    service=_service()
    calls=[]
    class Wfs:
        def feature_collection(self,definition,bbox):
            calls.append((definition.dataset_id,bbox))
            if definition.dataset_id=='hochwassergefahren':
                return {'features':[water([[13,51.998],[13,52.002]],40)]}
            if definition.dataset_id=='strassendaten':
                return {'features':[feature('LineString',[[12.9992,52.00008],[13.0008,52.00008]])]}
            return {'features':[]}
    service.wfs=Wfs()
    args=dict(world=_World(),provider=_Provider(),chunk_size=16,chunk_z=0,overlay_ids={'watercourses','bridge-placeholders'})
    a=service.chunk_contract(chunk_x=0,**args)
    b=service.chunk_contract(chunk_x=1,**args)
    assert not a['errors'] and not b['errors']
    assert {item['id'] for item in b['items']}=={'watercourses','bridge-placeholders'}
    assert len(calls)==3,'neighbour shares the source/profile/deck cache'
    assert all(bbox[0]<13 and bbox[2]>13.00032 for _,bbox in calls),'banks outside the requested tile are included'
    assert a['items'][1]['geometry']['decks']==b['items'][1]['geometry']['decks']
