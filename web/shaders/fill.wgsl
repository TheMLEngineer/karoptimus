// Fills a block with changing numbers, so that no memory can take a short cut through zeros.
struct Job { seed: u32 }
@group(0) @binding(0) var<uniform> job: Job;
@group(0) @binding(1) var<storage, read_write> words: array<vec4<u32>>;

@compute @workgroup_size(256)
fn main(@builtin(global_invocation_id) at: vec3<u32>, @builtin(num_workgroups) groups: vec3<u32>) {
    let place = at.x + at.y * groups.x * 256u;
    if (place >= arrayLength(&words)) { return; }
    let four = vec4<u32>(0u, 1u, 2u, 3u) + place * 4u + job.seed;
    let mixed = four * 0x9e3779b1u;
    words[place] = (mixed ^ (mixed >> vec4<u32>(15u))) * 0x85ebca77u;
}
