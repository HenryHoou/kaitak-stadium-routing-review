import assert from 'node:assert/strict'
import { test } from 'node:test'
import { walkingSegments } from '../src/replayTrail.js'

// Each endpoint carries the original time, xyz and state. Consecutive pairs
// are independent line segments, including when the renderer skips a jump.
const samples = [0, 10, 20, 30].map(t => [t, t, 0, 0, 1])
const times = events => walkingSegments({samples, events, relocation_history_complete: true},
                                        {assisted_scenario: true}).map(point => point[0])

test('a relocation on a frame cuts the outgoing segment', () => {
  assert.deepEqual(times([{ t: 10, kind: 'relocation' }]), [0, 10, 20, 30])
})

test('relocations between frames cut only their own intervals', () => {
  assert.deepEqual(times([{ t: 5, kind: 'relocation' }, { t: 7, kind: 'relocation' },
                          { t: 24, kind: 'relocation' }]), [10, 20])
})

test('continuous walking stays connected until arrival', () => {
  assert.deepEqual(times([]), [0, 10, 10, 20, 20, 30])
  assert.deepEqual(times([{ t: 10, kind: 'facility_queue' }]), times([]))
  const states = [0, 1, 1, 3, 3].map((state, i) => [10 * i, i, 0, 0, state])
  assert.deepEqual(walkingSegments({samples: states, events: []}, {}).map(p => p[0]), [10, 20, 20, 30])
})

test('unlogged assistance hides the line and an explicit unassisted run keeps it', () => {
  const legacy = { samples, events: [], relocation_history_complete: false }
  assert.deepEqual(walkingSegments(legacy, { assisted_scenario: true }), [])
  assert.deepEqual(walkingSegments(legacy, { relocation_enabled: true }), [])
  assert.deepEqual(walkingSegments(legacy, { assisted_scenario: true, relocation_enabled: false }).map(p => p[0]),
                   [0, 10, 10, 20, 20, 30])
})
