from dataclasses import replace
import math

import pytest

from test_earth_terrain_pipeline import _World, _Provider, _Client, _config
from src.world.earth.terrain_pipeline import _generated_content, apply_earth_surface_shell, generate_earth_terrain_chunk, TerrainChunkCache
from src.world.earth.terrain_reconstruction import sample_axis, reconstruct_samples


def test_surface_shell_retains_every_cell_intersected_by_a_twelve_metre_bank():
    size = 8
    corners = [(-4.25 if x < 4 else 8.5) for z in range(size+1) for x in range(size+1)]
    for cy in (-1, 0, 1):
        chunk = _generated_content(chunk_size=size, chunk_x=0, chunk_y=cy, chunk_z=0,
            min_y=-64, max_y=512, surfaces=[0]*(size*size), reference_fingerprint='steep', release_key='test',
            terrain={'surfaceShape': {'schemaVersion':'terrain-cut-cells.v1','cornerHeights':corners}})
        original = chunk['cells'][:]
        assert chunk['stats']['minimumSurfaceY'] == -5
        assert apply_earth_surface_shell(chunk)
        for z in range(size):
            for x in range(size):
                heights = [corners[x+dx+(size+1)*(z+dz)] for dx,dz in ((0,0),(1,0),(1,1),(0,1))]
                for y in range(size):
                    world_y=cy*size+y
                    if min(heights) < world_y+1 and max(heights) > world_y:
                        index=x+size*(y+size*z)
                        assert chunk['cells'][index] == original[index] > 0


def test_reconstruction_preserves_a_plane_and_does_not_overshoot_a_cliff():
    axis=sample_axis(16,1,0)
    samples={(x,z):100+.25*wx-.125*wz for z,wz in enumerate(axis) for x,wx in enumerate(axis)}
    heights,gradients,xs,zs=reconstruct_samples(samples,axis,axis)
    for (x,z),height in heights.items():
        assert height == pytest.approx(100+.25*xs[x]-.125*zs[z])
        assert gradients[x,z] == pytest.approx((.25,-.125))
    cliff={(x,z):10. if wx>=8 else 0. for z,wz in enumerate(axis) for x,wx in enumerate(axis)}
    heights,*_=reconstruct_samples(cliff,axis,axis)
    assert all(0<=h<=10 for h in heights.values())
    assert max(abs(heights[x+1,z]-heights[x,z]) for x in range(16) for z in range(17)) < 4


class GeographicClient(_Client):
    def terrain_grid(self,dataset_id,points,*,radius_m):
        self.grid_calls+=1
        return {'release_key':'release-1','items':[{'id':p['id'],'found':True,
            'value':100+math.sin((p['lon']-10)*100000/5)*2+(p['lat']-49)*100000*.1}
            for p in points]}


@pytest.mark.parametrize('step',[1.,3.])
def test_independently_generated_neighbours_share_heights_and_normals(tmp_path,step):
    client=GeographicClient()
    def generate(x,z):
        return generate_earth_terrain_chunk(world=_World(),provider=_Provider(),chunk_x=x,chunk_y=0,chunk_z=z,
            config=replace(_config(tmp_path),sample_step_m=step),client=client,cache=TerrainChunkCache(tmp_path))['metadata']['terrainSurface']
    west,east,north=generate(-1,-1),generate(0,-1),generate(-1,0)
    for i in range(17):
        assert west['cornerHeights'][16+17*i] == east['cornerHeights'][17*i]
        assert west['cornerHeights'][i+17*16] == north['cornerHeights'][i]
        assert west['cornerNormals'][(16+17*i)*3:(17+17*i)*3] == east['cornerNormals'][17*i*3:17*i*3+3]


def test_missing_anchor_never_creates_a_chunk_specific_height_datum(tmp_path):
    class MissingAnchor(GeographicClient):
        def terrain_grid(self,*args,**kwargs):
            result=super().terrain_grid(*args,**kwargs)
            result['items'][0].update(found=False,value=None)
            return result
    result=generate_earth_terrain_chunk(world=_World(),provider=_Provider(),chunk_x=0,chunk_y=0,chunk_z=0,
        config=_config(tmp_path),client=MissingAnchor(),cache=TerrainChunkCache(tmp_path))
    assert result['terrain']['fallback']
    assert 'Anker' in result['terrain']['reason']
