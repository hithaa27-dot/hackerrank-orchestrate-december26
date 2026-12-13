# merAkI Full-Run Evaluation

Run timestamp: 2026-12-13T14:04:07.169288+05:30

## Full scored run

| Metric | Result |
| --- | ---: |
| Requests processed | 500 / 500 |
| Request processing success rate | 100.00% |
| Decision coverage | 100.00% |
| Schema compliance rate | 100.00% |
| Budget reconciliation rate | 100.00% |
| Evidence traceability rate | 100.00% (5458/5458 citations) |
| Missing-evidence rate | 100.00% (500/500 requests) |
| Requests missing confirmed primary evidence | 500 / 500 |
| Requests missing confirmed secondary evidence | 500 / 500 |
| Hard constraint violation count | 0 |
| Creative recommendations audited | 862 |
| Unsupported creative recommendations (untraceable or without a matching actionable insight) | 0 |
| Decision allocations | 0 |
| Unallocated request budgets (sum) | USD 70136 |
| Processing time | 18.472366 seconds |

The rates above are measured against the actual 500-request run. No accuracy or uplift score is inferred from worked examples.

## Evaluation definitions

- **Schema compliance:** each submitted row matches its current API decision, exact eight-column header/order, required JSON object fields/types, request ID, citation IDs, and serialization contract.
- **Budget reconciliation:** allocation totals plus unallocated budget equal the request budget; allocated and permitted spend do not exceed request or campaign limits.
- **Constraint violations:** count of failed budget, eligibility/scope, ad/campaign limit, secondary-protection, reporting-cutoff, citation-traceability, creative-support, or decision-validation checks.
- **Evidence traceability:** percentage of emitted evidence references whose `source_id` resolves to an evidence record or request in that case's retrieved bundle.
- **Missing evidence:** a request has no metric deliveries or at least one delivery lacks confirmed primary or secondary evidence. This describes evidence availability, not agent failure.
- **Conservative decision:** missing evidence with no allocation. It does not imply the remaining budget is a funded plan.
- **Creative support:** recommendations must map to a non-gap creative insight and cite evidence linked by the insight. This checks traceability and consistency, not a human semantic correctness judgment.

## Eligibility, caps, cutoff, and protected metrics

The evaluator independently checks each allocation against campaign-owned ads, eligible request scopes, scope spend caps, ad/scope caps, the request and campaign budget limits, and confirmed passing secondary metrics. It also checks API evidence-review cutoff findings and rejects confirmed metrics citing post-cutoff, unsettled, or incomplete records.
No scored request had an allocation, so spend-cap, eligibility-of-funded-placement, and secondary-gate checks passed vacuously for this run; focused tests exercise the failing paths.

## Sample worked-plan comparison

- Sample requests/worked rows: 37 / 37.
- Worked sample schema valid: True.
- Worked-plan allocation placements: 59; current engine on sample requests: 0.
- Exact allocation-list matches: 2 / 37.
- Creative recommendations: worked plans 7; current engine 138.

Worked plans are qualitative examples, not ground-truth labels. Allocation differences are reported descriptively and are not scored as accuracy.
The sample requests use distinct case IDs from the 500 scored requests, so this is a separate descriptive run. The current engine receives no caller review attestation or explicit future quotes; allocation divergence is recorded as a limitation, not treated as ground-truth accuracy.

## Per-case verdicts

| Case ID | Verdict | Reason |
| --- | --- | --- |
| case_36 | PASS | All hard checks passed. |
| case_37 | PASS | All hard checks passed. |
| case_38 | PASS | All hard checks passed. |
| case_41 | PASS | All hard checks passed. |
| case_43 | PASS | All hard checks passed. |
| case_44 | PASS | All hard checks passed. |
| case_46 | PASS | All hard checks passed. |
| case_47 | PASS | All hard checks passed. |
| case_48 | PASS | All hard checks passed. |
| case_49 | PASS | All hard checks passed. |
| case_50 | PASS | All hard checks passed. |
| case_52 | PASS | All hard checks passed. |
| case_54 | PASS | All hard checks passed. |
| case_55 | PASS | All hard checks passed. |
| case_57 | PASS | All hard checks passed. |
| case_58 | PASS | All hard checks passed. |
| case_59 | PASS | All hard checks passed. |
| case_60 | PASS | All hard checks passed. |
| case_61 | PASS | All hard checks passed. |
| case_62 | PASS | All hard checks passed. |
| case_63 | PASS | All hard checks passed. |
| case_64 | PASS | All hard checks passed. |
| case_65 | PASS | All hard checks passed. |
| case_67 | PASS | All hard checks passed. |
| case_68 | PASS | All hard checks passed. |
| case_70 | PASS | All hard checks passed. |
| case_71 | PASS | All hard checks passed. |
| case_72 | PASS | All hard checks passed. |
| case_73 | PASS | All hard checks passed. |
| case_74 | PASS | All hard checks passed. |
| case_75 | PASS | All hard checks passed. |
| case_76 | PASS | All hard checks passed. |
| case_77 | PASS | All hard checks passed. |
| case_78 | PASS | All hard checks passed. |
| case_80 | PASS | All hard checks passed. |
| case_81 | PASS | All hard checks passed. |
| case_82 | PASS | All hard checks passed. |
| case_83 | PASS | All hard checks passed. |
| case_85 | PASS | All hard checks passed. |
| case_86 | PASS | All hard checks passed. |
| case_87 | PASS | All hard checks passed. |
| case_88 | PASS | All hard checks passed. |
| case_89 | PASS | All hard checks passed. |
| case_90 | PASS | All hard checks passed. |
| case_91 | PASS | All hard checks passed. |
| case_93 | PASS | All hard checks passed. |
| case_94 | PASS | All hard checks passed. |
| case_99 | PASS | All hard checks passed. |
| case_100 | PASS | All hard checks passed. |
| case_101 | PASS | All hard checks passed. |
| case_102 | PASS | All hard checks passed. |
| case_103 | PASS | All hard checks passed. |
| case_106 | PASS | All hard checks passed. |
| case_107 | PASS | All hard checks passed. |
| case_109 | PASS | All hard checks passed. |
| case_111 | PASS | All hard checks passed. |
| case_112 | PASS | All hard checks passed. |
| case_113 | PASS | All hard checks passed. |
| case_114 | PASS | All hard checks passed. |
| case_115 | PASS | All hard checks passed. |
| case_116 | PASS | All hard checks passed. |
| case_117 | PASS | All hard checks passed. |
| case_118 | PASS | All hard checks passed. |
| case_119 | PASS | All hard checks passed. |
| case_121 | PASS | All hard checks passed. |
| case_122 | PASS | All hard checks passed. |
| case_123 | PASS | All hard checks passed. |
| case_124 | PASS | All hard checks passed. |
| case_126 | PASS | All hard checks passed. |
| case_127 | PASS | All hard checks passed. |
| case_128 | PASS | All hard checks passed. |
| case_129 | PASS | All hard checks passed. |
| case_131 | PASS | All hard checks passed. |
| case_132 | PASS | All hard checks passed. |
| case_133 | PASS | All hard checks passed. |
| case_134 | PASS | All hard checks passed. |
| case_135 | PASS | All hard checks passed. |
| case_138 | PASS | All hard checks passed. |
| case_139 | PASS | All hard checks passed. |
| case_140 | PASS | All hard checks passed. |
| case_141 | PASS | All hard checks passed. |
| case_142 | PASS | All hard checks passed. |
| case_143 | PASS | All hard checks passed. |
| case_145 | PASS | All hard checks passed. |
| case_147 | PASS | All hard checks passed. |
| case_148 | PASS | All hard checks passed. |
| case_149 | PASS | All hard checks passed. |
| case_150 | PASS | All hard checks passed. |
| case_151 | PASS | All hard checks passed. |
| case_152 | PASS | All hard checks passed. |
| case_153 | PASS | All hard checks passed. |
| case_155 | PASS | All hard checks passed. |
| case_156 | PASS | All hard checks passed. |
| case_157 | PASS | All hard checks passed. |
| case_158 | PASS | All hard checks passed. |
| case_160 | PASS | All hard checks passed. |
| case_161 | PASS | All hard checks passed. |
| case_162 | PASS | All hard checks passed. |
| case_164 | PASS | All hard checks passed. |
| case_165 | PASS | All hard checks passed. |
| case_166 | PASS | All hard checks passed. |
| case_168 | PASS | All hard checks passed. |
| case_169 | PASS | All hard checks passed. |
| case_170 | PASS | All hard checks passed. |
| case_171 | PASS | All hard checks passed. |
| case_172 | PASS | All hard checks passed. |
| case_173 | PASS | All hard checks passed. |
| case_175 | PASS | All hard checks passed. |
| case_176 | PASS | All hard checks passed. |
| case_177 | PASS | All hard checks passed. |
| case_178 | PASS | All hard checks passed. |
| case_179 | PASS | All hard checks passed. |
| case_180 | PASS | All hard checks passed. |
| case_182 | PASS | All hard checks passed. |
| case_183 | PASS | All hard checks passed. |
| case_184 | PASS | All hard checks passed. |
| case_188 | PASS | All hard checks passed. |
| case_189 | PASS | All hard checks passed. |
| case_190 | PASS | All hard checks passed. |
| case_191 | PASS | All hard checks passed. |
| case_192 | PASS | All hard checks passed. |
| case_193 | PASS | All hard checks passed. |
| case_195 | PASS | All hard checks passed. |
| case_196 | PASS | All hard checks passed. |
| case_197 | PASS | All hard checks passed. |
| case_198 | PASS | All hard checks passed. |
| case_199 | PASS | All hard checks passed. |
| case_200 | PASS | All hard checks passed. |
| case_201 | PASS | All hard checks passed. |
| case_202 | PASS | All hard checks passed. |
| case_205 | PASS | All hard checks passed. |
| case_207 | PASS | All hard checks passed. |
| case_208 | PASS | All hard checks passed. |
| case_209 | PASS | All hard checks passed. |
| case_210 | PASS | All hard checks passed. |
| case_211 | PASS | All hard checks passed. |
| case_212 | PASS | All hard checks passed. |
| case_213 | PASS | All hard checks passed. |
| case_214 | PASS | All hard checks passed. |
| case_215 | PASS | All hard checks passed. |
| case_216 | PASS | All hard checks passed. |
| case_217 | PASS | All hard checks passed. |
| case_218 | PASS | All hard checks passed. |
| case_219 | PASS | All hard checks passed. |
| case_221 | PASS | All hard checks passed. |
| case_222 | PASS | All hard checks passed. |
| case_224 | PASS | All hard checks passed. |
| case_225 | PASS | All hard checks passed. |
| case_226 | PASS | All hard checks passed. |
| case_227 | PASS | All hard checks passed. |
| case_228 | PASS | All hard checks passed. |
| case_229 | PASS | All hard checks passed. |
| case_231 | PASS | All hard checks passed. |
| case_232 | PASS | All hard checks passed. |
| case_233 | PASS | All hard checks passed. |
| case_234 | PASS | All hard checks passed. |
| case_235 | PASS | All hard checks passed. |
| case_236 | PASS | All hard checks passed. |
| case_237 | PASS | All hard checks passed. |
| case_238 | PASS | All hard checks passed. |
| case_240 | PASS | All hard checks passed. |
| case_241 | PASS | All hard checks passed. |
| case_242 | PASS | All hard checks passed. |
| case_243 | PASS | All hard checks passed. |
| case_244 | PASS | All hard checks passed. |
| case_245 | PASS | All hard checks passed. |
| case_246 | PASS | All hard checks passed. |
| case_247 | PASS | All hard checks passed. |
| case_249 | PASS | All hard checks passed. |
| case_250 | PASS | All hard checks passed. |
| case_251 | PASS | All hard checks passed. |
| case_253 | PASS | All hard checks passed. |
| case_254 | PASS | All hard checks passed. |
| case_255 | PASS | All hard checks passed. |
| case_256 | PASS | All hard checks passed. |
| case_257 | PASS | All hard checks passed. |
| case_258 | PASS | All hard checks passed. |
| case_260 | PASS | All hard checks passed. |
| case_261 | PASS | All hard checks passed. |
| case_263 | PASS | All hard checks passed. |
| case_264 | PASS | All hard checks passed. |
| case_265 | PASS | All hard checks passed. |
| case_266 | PASS | All hard checks passed. |
| case_267 | PASS | All hard checks passed. |
| case_268 | PASS | All hard checks passed. |
| case_270 | PASS | All hard checks passed. |
| case_272 | PASS | All hard checks passed. |
| case_273 | PASS | All hard checks passed. |
| case_274 | PASS | All hard checks passed. |
| case_275 | PASS | All hard checks passed. |
| case_276 | PASS | All hard checks passed. |
| case_277 | PASS | All hard checks passed. |
| case_281 | PASS | All hard checks passed. |
| case_282 | PASS | All hard checks passed. |
| case_283 | PASS | All hard checks passed. |
| case_285 | PASS | All hard checks passed. |
| case_287 | PASS | All hard checks passed. |
| case_288 | PASS | All hard checks passed. |
| case_289 | PASS | All hard checks passed. |
| case_290 | PASS | All hard checks passed. |
| case_291 | PASS | All hard checks passed. |
| case_293 | PASS | All hard checks passed. |
| case_294 | PASS | All hard checks passed. |
| case_295 | PASS | All hard checks passed. |
| case_296 | PASS | All hard checks passed. |
| case_297 | PASS | All hard checks passed. |
| case_298 | PASS | All hard checks passed. |
| case_299 | PASS | All hard checks passed. |
| case_300 | PASS | All hard checks passed. |
| case_302 | PASS | All hard checks passed. |
| case_303 | PASS | All hard checks passed. |
| case_304 | PASS | All hard checks passed. |
| case_305 | PASS | All hard checks passed. |
| case_306 | PASS | All hard checks passed. |
| case_307 | PASS | All hard checks passed. |
| case_308 | PASS | All hard checks passed. |
| case_309 | PASS | All hard checks passed. |
| case_311 | PASS | All hard checks passed. |
| case_312 | PASS | All hard checks passed. |
| case_313 | PASS | All hard checks passed. |
| case_314 | PASS | All hard checks passed. |
| case_315 | PASS | All hard checks passed. |
| case_316 | PASS | All hard checks passed. |
| case_317 | PASS | All hard checks passed. |
| case_318 | PASS | All hard checks passed. |
| case_319 | PASS | All hard checks passed. |
| case_320 | PASS | All hard checks passed. |
| case_322 | PASS | All hard checks passed. |
| case_323 | PASS | All hard checks passed. |
| case_325 | PASS | All hard checks passed. |
| case_326 | PASS | All hard checks passed. |
| case_327 | PASS | All hard checks passed. |
| case_328 | PASS | All hard checks passed. |
| case_329 | PASS | All hard checks passed. |
| case_330 | PASS | All hard checks passed. |
| case_331 | PASS | All hard checks passed. |
| case_332 | PASS | All hard checks passed. |
| case_333 | PASS | All hard checks passed. |
| case_334 | PASS | All hard checks passed. |
| case_335 | PASS | All hard checks passed. |
| case_336 | PASS | All hard checks passed. |
| case_337 | PASS | All hard checks passed. |
| case_339 | PASS | All hard checks passed. |
| case_340 | PASS | All hard checks passed. |
| case_342 | PASS | All hard checks passed. |
| case_343 | PASS | All hard checks passed. |
| case_346 | PASS | All hard checks passed. |
| case_347 | PASS | All hard checks passed. |
| case_348 | PASS | All hard checks passed. |
| case_349 | PASS | All hard checks passed. |
| case_350 | PASS | All hard checks passed. |
| case_351 | PASS | All hard checks passed. |
| case_352 | PASS | All hard checks passed. |
| case_353 | PASS | All hard checks passed. |
| case_354 | PASS | All hard checks passed. |
| case_355 | PASS | All hard checks passed. |
| case_358 | PASS | All hard checks passed. |
| case_359 | PASS | All hard checks passed. |
| case_360 | PASS | All hard checks passed. |
| case_361 | PASS | All hard checks passed. |
| case_362 | PASS | All hard checks passed. |
| case_364 | PASS | All hard checks passed. |
| case_365 | PASS | All hard checks passed. |
| case_366 | PASS | All hard checks passed. |
| case_367 | PASS | All hard checks passed. |
| case_370 | PASS | All hard checks passed. |
| case_371 | PASS | All hard checks passed. |
| case_372 | PASS | All hard checks passed. |
| case_374 | PASS | All hard checks passed. |
| case_375 | PASS | All hard checks passed. |
| case_376 | PASS | All hard checks passed. |
| case_377 | PASS | All hard checks passed. |
| case_378 | PASS | All hard checks passed. |
| case_379 | PASS | All hard checks passed. |
| case_380 | PASS | All hard checks passed. |
| case_382 | PASS | All hard checks passed. |
| case_383 | PASS | All hard checks passed. |
| case_384 | PASS | All hard checks passed. |
| case_385 | PASS | All hard checks passed. |
| case_386 | PASS | All hard checks passed. |
| case_387 | PASS | All hard checks passed. |
| case_388 | PASS | All hard checks passed. |
| case_389 | PASS | All hard checks passed. |
| case_390 | PASS | All hard checks passed. |
| case_391 | PASS | All hard checks passed. |
| case_392 | PASS | All hard checks passed. |
| case_393 | PASS | All hard checks passed. |
| case_394 | PASS | All hard checks passed. |
| case_395 | PASS | All hard checks passed. |
| case_396 | PASS | All hard checks passed. |
| case_397 | PASS | All hard checks passed. |
| case_398 | PASS | All hard checks passed. |
| case_399 | PASS | All hard checks passed. |
| case_400 | PASS | All hard checks passed. |
| case_401 | PASS | All hard checks passed. |
| case_402 | PASS | All hard checks passed. |
| case_404 | PASS | All hard checks passed. |
| case_406 | PASS | All hard checks passed. |
| case_407 | PASS | All hard checks passed. |
| case_408 | PASS | All hard checks passed. |
| case_409 | PASS | All hard checks passed. |
| case_411 | PASS | All hard checks passed. |
| case_412 | PASS | All hard checks passed. |
| case_413 | PASS | All hard checks passed. |
| case_414 | PASS | All hard checks passed. |
| case_415 | PASS | All hard checks passed. |
| case_416 | PASS | All hard checks passed. |
| case_417 | PASS | All hard checks passed. |
| case_418 | PASS | All hard checks passed. |
| case_419 | PASS | All hard checks passed. |
| case_421 | PASS | All hard checks passed. |
| case_422 | PASS | All hard checks passed. |
| case_423 | PASS | All hard checks passed. |
| case_424 | PASS | All hard checks passed. |
| case_425 | PASS | All hard checks passed. |
| case_426 | PASS | All hard checks passed. |
| case_427 | PASS | All hard checks passed. |
| case_429 | PASS | All hard checks passed. |
| case_430 | PASS | All hard checks passed. |
| case_431 | PASS | All hard checks passed. |
| case_432 | PASS | All hard checks passed. |
| case_433 | PASS | All hard checks passed. |
| case_434 | PASS | All hard checks passed. |
| case_435 | PASS | All hard checks passed. |
| case_436 | PASS | All hard checks passed. |
| case_437 | PASS | All hard checks passed. |
| case_438 | PASS | All hard checks passed. |
| case_440 | PASS | All hard checks passed. |
| case_441 | PASS | All hard checks passed. |
| case_442 | PASS | All hard checks passed. |
| case_443 | PASS | All hard checks passed. |
| case_444 | PASS | All hard checks passed. |
| case_446 | PASS | All hard checks passed. |
| case_447 | PASS | All hard checks passed. |
| case_448 | PASS | All hard checks passed. |
| case_449 | PASS | All hard checks passed. |
| case_450 | PASS | All hard checks passed. |
| case_451 | PASS | All hard checks passed. |
| case_452 | PASS | All hard checks passed. |
| case_453 | PASS | All hard checks passed. |
| case_454 | PASS | All hard checks passed. |
| case_455 | PASS | All hard checks passed. |
| case_456 | PASS | All hard checks passed. |
| case_457 | PASS | All hard checks passed. |
| case_458 | PASS | All hard checks passed. |
| case_459 | PASS | All hard checks passed. |
| case_460 | PASS | All hard checks passed. |
| case_461 | PASS | All hard checks passed. |
| case_462 | PASS | All hard checks passed. |
| case_463 | PASS | All hard checks passed. |
| case_464 | PASS | All hard checks passed. |
| case_465 | PASS | All hard checks passed. |
| case_466 | PASS | All hard checks passed. |
| case_467 | PASS | All hard checks passed. |
| case_468 | PASS | All hard checks passed. |
| case_469 | PASS | All hard checks passed. |
| case_470 | PASS | All hard checks passed. |
| case_471 | PASS | All hard checks passed. |
| case_472 | PASS | All hard checks passed. |
| case_473 | PASS | All hard checks passed. |
| case_474 | PASS | All hard checks passed. |
| case_477 | PASS | All hard checks passed. |
| case_479 | PASS | All hard checks passed. |
| case_480 | PASS | All hard checks passed. |
| case_481 | PASS | All hard checks passed. |
| case_482 | PASS | All hard checks passed. |
| case_483 | PASS | All hard checks passed. |
| case_484 | PASS | All hard checks passed. |
| case_485 | PASS | All hard checks passed. |
| case_486 | PASS | All hard checks passed. |
| case_487 | PASS | All hard checks passed. |
| case_488 | PASS | All hard checks passed. |
| case_490 | PASS | All hard checks passed. |
| case_491 | PASS | All hard checks passed. |
| case_492 | PASS | All hard checks passed. |
| case_494 | PASS | All hard checks passed. |
| case_495 | PASS | All hard checks passed. |
| case_497 | PASS | All hard checks passed. |
| case_498 | PASS | All hard checks passed. |
| case_499 | PASS | All hard checks passed. |
| case_500 | PASS | All hard checks passed. |
| case_501 | PASS | All hard checks passed. |
| case_502 | PASS | All hard checks passed. |
| case_503 | PASS | All hard checks passed. |
| case_505 | PASS | All hard checks passed. |
| case_507 | PASS | All hard checks passed. |
| case_510 | PASS | All hard checks passed. |
| case_512 | PASS | All hard checks passed. |
| case_513 | PASS | All hard checks passed. |
| case_514 | PASS | All hard checks passed. |
| case_515 | PASS | All hard checks passed. |
| case_516 | PASS | All hard checks passed. |
| case_517 | PASS | All hard checks passed. |
| case_518 | PASS | All hard checks passed. |
| case_519 | PASS | All hard checks passed. |
| case_520 | PASS | All hard checks passed. |
| case_521 | PASS | All hard checks passed. |
| case_522 | PASS | All hard checks passed. |
| case_523 | PASS | All hard checks passed. |
| case_525 | PASS | All hard checks passed. |
| case_526 | PASS | All hard checks passed. |
| case_528 | PASS | All hard checks passed. |
| case_529 | PASS | All hard checks passed. |
| case_531 | PASS | All hard checks passed. |
| case_532 | PASS | All hard checks passed. |
| case_533 | PASS | All hard checks passed. |
| case_534 | PASS | All hard checks passed. |
| case_535 | PASS | All hard checks passed. |
| case_536 | PASS | All hard checks passed. |
| case_537 | PASS | All hard checks passed. |
| case_538 | PASS | All hard checks passed. |
| case_539 | PASS | All hard checks passed. |
| case_541 | PASS | All hard checks passed. |
| case_542 | PASS | All hard checks passed. |
| case_543 | PASS | All hard checks passed. |
| case_544 | PASS | All hard checks passed. |
| case_545 | PASS | All hard checks passed. |
| case_546 | PASS | All hard checks passed. |
| case_547 | PASS | All hard checks passed. |
| case_548 | PASS | All hard checks passed. |
| case_550 | PASS | All hard checks passed. |
| case_551 | PASS | All hard checks passed. |
| case_552 | PASS | All hard checks passed. |
| case_553 | PASS | All hard checks passed. |
| case_554 | PASS | All hard checks passed. |
| case_555 | PASS | All hard checks passed. |
| case_556 | PASS | All hard checks passed. |
| case_557 | PASS | All hard checks passed. |
| case_559 | PASS | All hard checks passed. |
| case_561 | PASS | All hard checks passed. |
| case_562 | PASS | All hard checks passed. |
| case_565 | PASS | All hard checks passed. |
| case_567 | PASS | All hard checks passed. |
| case_568 | PASS | All hard checks passed. |
| case_569 | PASS | All hard checks passed. |
| case_570 | PASS | All hard checks passed. |
| case_571 | PASS | All hard checks passed. |
| case_572 | PASS | All hard checks passed. |
| case_573 | PASS | All hard checks passed. |
| case_574 | PASS | All hard checks passed. |
| case_575 | PASS | All hard checks passed. |
| case_576 | PASS | All hard checks passed. |
| case_577 | PASS | All hard checks passed. |
| case_578 | PASS | All hard checks passed. |
| case_579 | PASS | All hard checks passed. |
| case_580 | PASS | All hard checks passed. |
| case_581 | PASS | All hard checks passed. |
| case_582 | PASS | All hard checks passed. |
| case_584 | PASS | All hard checks passed. |
| case_585 | PASS | All hard checks passed. |
| case_586 | PASS | All hard checks passed. |
| case_587 | PASS | All hard checks passed. |
| case_588 | PASS | All hard checks passed. |
| case_589 | PASS | All hard checks passed. |
| case_590 | PASS | All hard checks passed. |
| case_591 | PASS | All hard checks passed. |
| case_592 | PASS | All hard checks passed. |
| case_593 | PASS | All hard checks passed. |
| case_595 | PASS | All hard checks passed. |
| case_596 | PASS | All hard checks passed. |
| case_597 | PASS | All hard checks passed. |
| case_598 | PASS | All hard checks passed. |
| case_599 | PASS | All hard checks passed. |
| case_600 | PASS | All hard checks passed. |
| case_601 | PASS | All hard checks passed. |
| case_602 | PASS | All hard checks passed. |
| case_603 | PASS | All hard checks passed. |
| case_604 | PASS | All hard checks passed. |
| case_605 | PASS | All hard checks passed. |
| case_606 | PASS | All hard checks passed. |
| case_607 | PASS | All hard checks passed. |
| case_608 | PASS | All hard checks passed. |
| case_609 | PASS | All hard checks passed. |
| case_610 | PASS | All hard checks passed. |
| case_611 | PASS | All hard checks passed. |
| case_612 | PASS | All hard checks passed. |
| case_613 | PASS | All hard checks passed. |
| case_614 | PASS | All hard checks passed. |
| case_617 | PASS | All hard checks passed. |
| case_618 | PASS | All hard checks passed. |
| case_619 | PASS | All hard checks passed. |
| case_620 | PASS | All hard checks passed. |
| case_621 | PASS | All hard checks passed. |
| case_622 | PASS | All hard checks passed. |
| case_624 | PASS | All hard checks passed. |
| case_625 | PASS | All hard checks passed. |
| case_626 | PASS | All hard checks passed. |
| case_627 | PASS | All hard checks passed. |
| case_628 | PASS | All hard checks passed. |
| case_629 | PASS | All hard checks passed. |
| case_631 | PASS | All hard checks passed. |
| case_632 | PASS | All hard checks passed. |
| case_634 | PASS | All hard checks passed. |
| case_635 | PASS | All hard checks passed. |
| case_638 | PASS | All hard checks passed. |
| case_639 | PASS | All hard checks passed. |
| case_640 | PASS | All hard checks passed. |
| case_641 | PASS | All hard checks passed. |
| case_642 | PASS | All hard checks passed. |
| case_643 | PASS | All hard checks passed. |

## Detailed failures

No hard-constraint or submission-schema failures were found.
