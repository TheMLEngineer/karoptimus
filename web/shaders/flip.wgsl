// The planted fault: the lowest bit of one number, flipped in the card's own memory.
struct Job { word: u32 }
@group(0) @binding(0) var<uniform> job: Job;
@group(0) @binding(1) var<storage, read_write> words: array<u32>;

@compute @workgroup_size(1)
fn main() {
    words[job.word] = words[job.word] ^ 1u;
}
