;; The four small loops of the browser check that must run at full speed. Everything else is plain JavaScript.
;; tools/build_web.py turns this file into the bytes inside js/generated.js. Any other assembler for this format works
;; too. js/kernels.js holds the same loops in JavaScript, for a browser without these instructions.
(module
  (memory (export "memory") 1)

  ;; c = a x b for square matrices of 32-bit floats, n is a multiple of 4
  (func (export "gemm") (param $a i32) (param $b i32) (param $c i32) (param $n i32)
    (local $row i32) (local $end i32) (local $k i32) (local $i i32) (local $to i32) (local $from i32) (local $one v128)
    local.get $n
    i32.const 2
    i32.shl
    local.set $row
    loop $each_row
      local.get $c
      local.get $row
      i32.add
      local.set $end
      local.get $c
      local.set $to
      loop $clear
        local.get $to
        v128.const i32x4 0 0 0 0
        v128.store
        local.get $to
        i32.const 16
        i32.add
        local.tee $to
        local.get $end
        i32.lt_u
        br_if $clear
      end
      local.get $b
      local.set $from
      i32.const 0
      local.set $k
      loop $each_column_of_a
        local.get $a
        v128.load32_splat
        local.set $one
        local.get $c
        local.set $to
        loop $add
          local.get $to
          local.get $to
          v128.load
          local.get $one
          local.get $from
          v128.load
          f32x4.mul
          f32x4.add
          v128.store
          local.get $from
          i32.const 16
          i32.add
          local.set $from
          local.get $to
          i32.const 16
          i32.add
          local.tee $to
          local.get $end
          i32.lt_u
          br_if $add
        end
        local.get $a
        i32.const 4
        i32.add
        local.set $a
        local.get $k
        i32.const 1
        i32.add
        local.tee $k
        local.get $n
        i32.lt_u
        br_if $each_column_of_a
      end
      local.get $end
      local.set $c
      local.get $i
      i32.const 1
      i32.add
      local.tee $i
      local.get $n
      i32.lt_u
      br_if $each_row
    end)

  ;; the pattern of js/kernels.js for four places at once: it depends on the place, so crossed addresses show too
  (func $pattern (param $places v128) (result v128)
    (local $x v128)
    local.get $places
    v128.const i32x4 0x9e3779b1 0x9e3779b1 0x9e3779b1 0x9e3779b1
    i32x4.mul
    local.tee $x
    local.get $x
    i32.const 15
    i32x4.shr_u
    v128.xor
    v128.const i32x4 0x85ebca77 0x85ebca77 0x85ebca77 0x85ebca77
    i32x4.mul
    local.tee $x
    local.get $x
    i32.const 13
    i32x4.shr_u
    v128.xor)

  ;; writes the pattern, or with a mask of ones its inverse. The number of bytes is a multiple of 16
  (func (export "fill") (param $at i32) (param $bytes i32) (param $seed i32) (param $mask i32)
    (local $end i32) (local $places v128)
    local.get $at
    local.get $bytes
    i32.add
    local.set $end
    local.get $seed
    i32x4.splat
    v128.const i32x4 0 1 2 3
    i32x4.add
    local.set $places
    loop $next
      local.get $at
      local.get $places
      call $pattern
      local.get $mask
      i32x4.splat
      v128.xor
      v128.store
      local.get $places
      v128.const i32x4 4 4 4 4
      i32x4.add
      local.set $places
      local.get $at
      i32.const 16
      i32.add
      local.tee $at
      local.get $end
      i32.lt_u
      br_if $next
    end)

  ;; how many bits differ from what fill wrote
  (func (export "wrong_bits") (param $at i32) (param $bytes i32) (param $seed i32) (param $mask i32) (result i32)
    (local $end i32) (local $places v128) (local $sum v128)
    local.get $at
    local.get $bytes
    i32.add
    local.set $end
    local.get $seed
    i32x4.splat
    v128.const i32x4 0 1 2 3
    i32x4.add
    local.set $places
    loop $next
      local.get $sum
      local.get $places
      call $pattern
      local.get $mask
      i32x4.splat
      v128.xor
      local.get $at
      v128.load
      v128.xor
      i8x16.popcnt
      i16x8.extadd_pairwise_i8x16_u
      i32x4.extadd_pairwise_i16x8_u
      i32x4.add
      local.set $sum
      local.get $places
      v128.const i32x4 4 4 4 4
      i32x4.add
      local.set $places
      local.get $at
      i32.const 16
      i32.add
      local.tee $at
      local.get $end
      i32.lt_u
      br_if $next
    end
    local.get $sum
    i32x4.extract_lane 0
    local.get $sum
    i32x4.extract_lane 1
    i32.add
    local.get $sum
    i32x4.extract_lane 2
    i32.add
    local.get $sum
    i32x4.extract_lane 3
    i32.add)

  ;; reads every byte once, 64 at a time, and returns a sum so that no compiler leaves the reading out
  (func (export "read") (param $at i32) (param $bytes i32) (result i32)
    (local $end i32) (local $s0 v128) (local $s1 v128) (local $s2 v128) (local $s3 v128)
    local.get $at
    local.get $bytes
    i32.add
    local.set $end
    loop $next
      local.get $s0
      local.get $at
      v128.load
      i32x4.add
      local.set $s0
      local.get $s1
      local.get $at
      v128.load offset=16
      i32x4.add
      local.set $s1
      local.get $s2
      local.get $at
      v128.load offset=32
      i32x4.add
      local.set $s2
      local.get $s3
      local.get $at
      v128.load offset=48
      i32x4.add
      local.set $s3
      local.get $at
      i32.const 64
      i32.add
      local.tee $at
      local.get $end
      i32.lt_u
      br_if $next
    end
    local.get $s0
    local.get $s1
    i32x4.add
    local.get $s2
    i32x4.add
    local.get $s3
    i32x4.add
    local.tee $s0
    i32x4.extract_lane 0
    local.get $s0
    i32x4.extract_lane 1
    i32.add
    local.get $s0
    i32x4.extract_lane 2
    i32.add
    local.get $s0
    i32x4.extract_lane 3
    i32.add))
