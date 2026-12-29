// Reads one block completely, as a language model reads one part of its weights for each word it writes.
@group(0) @binding(0) var<storage, read> weights: array<vec4<u32>>;
@group(0) @binding(1) var<storage, read_write> sums: array<u32>;

const STEPS = 32u;

@compute @workgroup_size(256)
fn main(@builtin(workgroup_id) group: vec3<u32>, @builtin(local_invocation_index) one: u32) {
    let first = group.x * 256u * STEPS + one;
    var sum = vec4<u32>(0u);
    for (var step = 0u; step < STEPS; step++) {
        sum += weights[first + step * 256u];
    }
    let all = sum.x ^ sum.y ^ sum.z ^ sum.w;
    if (all == 0x9e3779b1u) { sums[one] = all; }    // almost never true, but the card can't know and has to read
}
