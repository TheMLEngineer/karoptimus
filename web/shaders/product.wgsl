// c = a x b in 32-bit floats. All numbers are whole and every partial sum stays within 2^24, so each result has to be
// exactly right: no rounding can excuse a difference.
struct Job { n: u32 }
@group(0) @binding(0) var<uniform> job: Job;
@group(0) @binding(1) var<storage, read> a: array<f32>;
@group(0) @binding(2) var<storage, read> b: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read_write> c: array<vec4<f32>>;

@compute @workgroup_size(8, 8)
fn main(@builtin(global_invocation_id) at: vec3<u32>) {
    let width = job.n / 4u;
    if (at.x >= width || at.y >= job.n) { return; }
    var sum = vec4<f32>(0.0);
    for (var k = 0u; k < job.n; k++) {
        sum += a[at.y * job.n + k] * b[k * width + at.x];
    }
    c[at.y * width + at.x] = sum;
}
