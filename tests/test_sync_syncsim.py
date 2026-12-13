"""The cluster across several copies (tests/syncsim.py; A8.9, A8.20, R20.9, R20.12): two, three and
five copies, each the real `cluster` and `session` over a fake network that delays and reorders,
duplicates `records` messages, drops connections and cuts copies off, each copy on a clock of its
own; scenarios written out (a newcomer heard of through another copy, a removal reaching the
removed computer, Unpair this computer handed over, a partition healed, names on clocks set apart)
and the seed's own (Hypothesis): once connected, every two copies that hold each other in hold the
same members, and a copy whose removal another holds is told.

Why: a cluster's copies only ever meet a few at a time, in any order, over a network that loses
connections. A rule that works between two copies in a test of its own can still leave a third
listing a computer the others removed, or a removed computer syncing on (testing.md, "What tier 1
covers": Sync; A8.20's simulation)."""

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from syncsim import Sim, computer_id

from musikata_core.sync import cluster, keys, pairing


def names(sim, i):
    """The names copy `i` lists, by computer: 0 is Desktop, 1 Laptop, and so on."""
    view = sim.copies[i].view()
    by_id = {c.computer: c.n for c in sim.copies}
    return [m.name for m in sorted(view.members, key=lambda m: by_id[m.computer])]


def settled(sim):
    sim.heal()
    return sim.verdict()


def test_a_newcomer_is_heard_of_through_the_copy_that_introduced_it():
    sim = Sim(3, seed=1)
    sim.found(0)
    sim.pair(0, 1)
    sim.cut(0)
    sim.pair(1, 2)  # 0 is away: it hears of 2 from 1, or from 2 itself
    sim.connect_all()
    sim.run()
    assert names(sim, 0) == ["Desktop", "Laptop"]
    v = settled(sim)
    assert names(sim, 0) == names(sim, 1) == names(sim, 2) == ["Desktop", "Laptop", "Studio-PC"]
    assert v.agreed and len(v.mutual) == 3 and not v.untold


def test_a_newcomer_calling_a_copy_that_never_heard_of_it_is_let_in_by_its_vouching_records():
    sim = Sim(3, seed=2)
    sim.found(0)
    sim.pair(0, 1)
    sim.pair(1, 2)
    sim.cut(1)  # only 2 can tell 0 of 2
    sim.connect_all()
    sim.run()
    assert sim.holds_in(0, 2) and sim.holds_in(2, 0)


def test_a_removal_reaches_every_copy_and_the_removed_computer_is_told_by_its_refusal():
    sim = Sim(3, seed=3)
    sim.found(0)
    sim.pair(0, 1)
    sim.pair(0, 2)
    settled(sim)
    sim.cut(1)
    sim.remove(0, 1)
    sim.connect_all()
    sim.run()
    assert names(sim, 2) == ["Desktop", "Studio-PC"]
    assert sim.copies[1].inside  # away: it doesn't know yet
    v = settled(sim)
    assert not sim.copies[1].inside and not v.untold
    notice = sim.copies[1].view().notice(sim.copies[1].fp)
    assert (notice.left, notice.by) == (False, "Desktop")
    assert names(sim, 0) == names(sim, 2) == ["Desktop", "Studio-PC"]


def test_unpair_this_computer_is_handed_to_a_copy_and_from_it_to_the_others():
    sim = Sim(3, seed=4)
    sim.found(0)
    sim.pair(0, 1)
    sim.pair(0, 2)
    settled(sim)
    sim.cut(0)
    sim.leave(2)
    (own,) = [r for r in sim.copies[2].records.work_out().removals]
    assert own.fingerprint not in sim.copies[2].delivered
    sim.connect_all()
    sim.run()
    assert own.fingerprint in sim.copies[2].delivered  # 1 holds it: 2 calls no one now
    assert not cluster.deliveries(sim.copies[2].records, sim.copies[2].computer, {own.fingerprint})
    assert names(sim, 1) == ["Desktop", "Laptop"]
    v = settled(sim)
    assert names(sim, 0) == ["Desktop", "Laptop"] and v.agreed
    notice = sim.copies[2].view().notice(sim.copies[2].fp)
    assert notice.left and notice.by == "Studio-PC"


def test_two_removals_made_apart_both_stand_on_every_copy():
    sim = Sim(5, seed=5)
    sim.found(0)
    for j in (1, 2, 3, 4):
        sim.pair(0, j)
    settled(sim)
    sim.cut(1)
    sim.remove(1, 3)
    sim.join(1)
    sim.cut(2)
    sim.remove(2, 4)
    v = settled(sim)
    assert names(sim, 0) == names(sim, 1) == names(sim, 2) == ["Desktop", "Laptop", "Studio-PC"]
    assert v.agreed and not v.untold
    assert not sim.copies[3].inside and not sim.copies[4].inside


def test_the_newest_name_wins_on_every_copy_whatever_their_clocks():
    sim = Sim(3, seed=6, skew_ms=200_000)
    sim.found(0)
    sim.pair(0, 1)
    sim.pair(0, 2)
    settled(sim)
    sim.cut(1)
    sim.rename(1, "Old")
    sim.now += 5_000
    sim.rename(1, "New")
    sim.join(1)
    settled(sim)
    assert names(sim, 0) == names(sim, 2) == ["Desktop", "New", "Studio-PC"]


def test_a_key_lost_while_paired_is_paired_again_in_place_and_its_old_key_refused():
    sim = Sim(3, seed=7)
    sim.found(0)
    sim.pair(0, 1)
    sim.pair(0, 2)
    settled(sim)
    old = sim.copies[1].fp
    sim.rekey(1)
    assert not sim.copies[1].inside
    sim.pair(0, 1)  # its introduction replaces the old key, under its id
    v = settled(sim)
    view = sim.copies[2].view()
    assert view.member(sim.copies[1].computer).fingerprint == sim.copies[1].fp != old
    assert old in view.replaced and old in view.removed  # its old key can bring no one in
    assert v.agreed and len(v.mutual) == 3 and not sim.gaps()


def test_a_removed_computer_paired_again_makes_a_new_key_first():
    sim = Sim(2, seed=8)
    sim.found(0)
    sim.pair(0, 1)
    sim.remove(0, 1)
    old = sim.copies[1].fp
    sim.pair(0, 1)
    assert sim.copies[1].fp != old and sim.copies[1].inside
    assert settled(sim).agreed


def test_a_partition_heals_and_the_records_flow_both_ways():
    sim = Sim(5, seed=9, drop=0.05, duplicate=0.3)
    sim.found(0)
    for j in (1, 2, 3, 4):
        sim.pair(0, j)
    settled(sim)
    for i in (0, 1):
        sim.cut(i)
    sim.rename(2, "Two")
    sim.remove(3, 4)
    sim.cut_off = {2, 3, 4}
    sim.rename(1, "One")
    sim.connect_all()
    sim.run()
    v = settled(sim)
    assert v.agreed and not v.untold
    assert names(sim, 0) == names(sim, 1) == ["Desktop", "One", "Two", "Media-PC"]


def test_a_simulation_is_the_same_run_again_from_its_seed():
    def run():
        sim = Sim(5, seed=1234, drop=0.05, duplicate=0.2)
        sim.random_steps(40)
        sim.heal()
        return sim.log, sim.verdict().views, [c.fp for c in sim.copies]

    assert run() == run()


def test_without_removals_every_paired_copy_ends_holding_every_other():
    for seed in range(30):
        sim = Sim(5, seed=seed, drop=0.05, duplicate=0.2)
        sim.found(0)
        for _ in range(30):
            i, j = sim.rng.randrange(5), sim.rng.randrange(5)
            roll = sim.rng.random()
            if roll < 0.3:
                sim.pair(i, j)
            elif roll < 0.5:
                sim.rename(i, f"N{sim.rng.randrange(9)}")
            elif roll < 0.6:
                sim.cut(i)
            elif roll < 0.7:
                sim.join(i)
            else:
                sim.connect_all()
            sim.run(until=sim.now + 30)
        v = settled(sim)
        paired = [c.n for c in sim.copies if c.records is not None]
        assert v.inside == set(paired), seed
        assert len(v.mutual) == len(paired) * (len(paired) - 1) // 2, seed
        assert v.agreed and not v.stranded, seed


def test_a_stranded_newcomer_is_told_and_stops_listing_itself_paired():
    """Laptop (1) pairs Studio-PC (2) while Desktop (0), away, removes Laptop knowing nothing of
    it: Studio-PC's introduction is void, and the refusal it meets says so."""
    sim = Sim(3, seed=11, skew_ms=0)
    sim.found(0)
    sim.pair(0, 1)
    sim.cut(0)
    sim.pair(1, 2)
    sim.join(0)
    sim.cut(1)
    sim.cut(2)
    sim.remove(0, 1)
    v = settled(sim)
    assert not v.stranded and not sim.gaps()
    two = sim.copies[2]
    notice = two.view().notice(two.fp)
    assert (notice.kind, notice.introducer, notice.by) == (cluster.VOID, "Laptop", "Desktop")
    assert not two.inside and not two.view().paired(two.computer)


def test_two_copies_that_removed_each_other_with_no_third_both_get_their_notice():
    sim = Sim(2, seed=12)
    sim.found(0)
    sim.pair(0, 1)
    settled(sim)
    sim.cut(0)
    sim.remove(0, 1)
    sim.remove(1, 0)
    settled(sim)
    for c, by in ((sim.copies[0], "Laptop"), (sim.copies[1], "Desktop")):
        notice = c.view().notice(c.fp)
        assert (notice.kind, notice.by) == (cluster.REMOVED, by)
    assert not sim.gaps()
    for c in sim.copies:
        assert not cluster.deliveries(c.records, c.computer, c.delivered)  # delivered: no calls


def test_a_removal_waits_for_the_removed_computer_and_is_handed_over_when_it_returns():
    sim = Sim(3, seed=13)
    sim.found(0)
    sim.pair(0, 1)
    sim.pair(0, 2)
    settled(sim)
    sim.cut(1)
    sim.remove(0, 1)
    sim.connect_all()
    sim.run()
    (owed,) = cluster.deliveries(
        sim.copies[0].records, sim.copies[0].computer, sim.copies[0].delivered
    )
    assert owed.computer == sim.copies[1].computer
    settled(sim)
    assert owed.removal in sim.copies[0].delivered and not sim.copies[1].inside


def test_a_computer_that_left_and_then_lost_its_key_still_hands_over_its_removal():
    sim = Sim(3, seed=14)
    sim.found(0)
    sim.pair(0, 1)
    sim.pair(0, 2)
    settled(sim)
    sim.cut(1)
    sim.leave(1)
    sim.rekey(1)  # the removal was signed by the key it has lost
    v = settled(sim)
    assert not sim.gaps() and v.agreed
    assert names(sim, 0) == names(sim, 2) == ["Desktop", "Studio-PC"]
    (own,) = sim.copies[1].view().removals
    assert own.fingerprint in sim.copies[1].delivered


@pytest.mark.parametrize("copies", [2, 3, 5])
@settings(deadline=None)
@given(seed=st.integers(0, 2**32 - 1), drop=st.sampled_from([0.0, 0.02, 0.1]))
@example(seed=0, drop=0.0)
@example(seed=479001599, drop=0.02)  # the deep run's: a chain through a new key's old one
def test_any_scenario_on_any_network_agrees_once_connected(copies, seed, drop):
    """The seed's own scenario (pairing, removing, leaving, renaming, keys lost, copies cut off and
    joined, connections dropped, records duplicated), then every copy joined: every two copies that
    hold each other in hold the same members, and no copy holds itself in while a copy it holds in
    holds its removal; no newcomer is left stranded, every removal of another reaches the computer
    it removes, every self-removal reaches another copy when there is one to take it, and two
    copies that removed each other both have their notices (`Sim.gaps`)."""
    sim = Sim(copies, seed=seed, drop=drop, duplicate=0.2)
    sim.random_steps(30)
    v = settled(sim)
    assert v.agreed, sim.log
    assert not v.untold, sim.log
    assert not sim.gaps(), (sim.gaps(), sim.log)
    for a, b in v.mutual:
        assert sim.copies[a].records.fingerprints == sim.copies[b].records.fingerprints
    for i in v.inside:
        assert sim.copies[i].view().is_in(keys.fingerprint(sim.copies[i].key.public))


# ---------- pairing over the network (#177, S2)


@pytest.mark.parametrize("n", [2, 3, 5])
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_newcomers_paired_live_into_a_cluster_then_gossip_converges(n, seed):
    """A8.8 end to end in the simulation: copy 0 founds by pairing copy 1, each later newcomer
    pairs with a copy already in (any of them, the seed's choice), the pairing's records kept as
    it ends; then the copies gossip until every two hold each other in, alike."""
    sim = Sim(n, seed=seed)
    assert sim.pair_live(0, 1)
    for k in range(2, n):
        introducer = sim.rng.choice([i for i in range(k) if sim.copies[i].inside])
        assert sim.pair_live(introducer, k), sim.log[-1]
        assert sim.holds_in(k, introducer) and sim.holds_in(introducer, k)
    v = settled(sim)
    assert v.agreed and v.inside == frozenset(range(n))
    assert len(v.mutual) == n * (n - 1) // 2 and not v.untold and not v.stranded
    assert not sim.gaps()
    # the library founded is the founder's, and every copy holds every name it signed
    view = sim.copies[n - 1].view()
    assert view.library == sim.copies[0].records.library
    assert sorted(m.name for m in view.members) == sorted(c.name for c in sim.copies)


@pytest.mark.parametrize("seed", range(6))
def test_pairing_again_after_a_connection_cut_is_harmless(seed):
    """The network drops connections while newcomers pair: a pairing cut leaves the newcomer as
    it was (or paired, once it holds its introduction), and pairing again until it is in adds no
    record twice; the copies then converge."""
    sim = Sim(3, seed=seed, drop=0.15)
    for introducer, newcomer in ((0, 1), (1, 2)):
        for _ in range(40):
            if sim.pair_live(introducer, newcomer) or sim.holds_in(newcomer, newcomer):
                break
        else:  # pragma: no cover - a 15 % drop lets one of 40 tries through
            raise AssertionError(sim.log[-5:])
    v = settled(sim)
    assert v.agreed and v.inside == frozenset(range(3)) and not sim.gaps()
    records = sim.copies[0].records
    intros = [r for r in records if r.kind == "introduction"]
    assert sorted(r.computer for r in intros) == sorted({r.computer for r in intros})


def test_a_copy_paired_already_pairs_again_without_writing():
    sim = Sim(2, seed=9)
    assert sim.pair_live(0, 1)
    before = sim.copies[0].records.fingerprints
    assert sim.pair_live(0, 1)
    assert sim.copies[0].records.fingerprints == before
    assert "paired" in sim.log[-1]


def three_paired(seed):
    sim = Sim(3, seed=seed)
    assert sim.pair_live(0, 1) and sim.pair_live(0, 2)
    sim.heal()
    return sim


@pytest.mark.parametrize("seed", range(3))
def test_a_computer_with_a_new_key_is_paired_again_live_in_place(seed):
    """Its key lost, its id kept: it holds the cluster's records it is out of, and pairs again
    with a copy whose request asks "It has a new key"; the introduction replaces its old key."""
    sim = three_paired(seed)
    old = sim.copies[1].fp
    sim.rekey(1)
    assert sim.pair_live(0, 1), sim.log[-1]
    pa, pb = sim.last
    assert pa.outcome.kind is pairing.Kind.REKEY and pa.again == sim.copies[1].computer
    assert old in sim.copies[0].view().replaced and old in sim.copies[0].view().removed
    v = settled(sim)
    assert v.agreed and v.inside == frozenset(range(3)) and not sim.gaps()


@pytest.mark.parametrize("seed", range(3))
def test_a_removed_computer_pairing_again_is_told_then_pairs_under_a_new_key(seed):
    """Unpaired while away and never told, it pairs again: not "paired already", it is handed the
    removal and keeps it (its notice); under its old key it is refused as removed, handed it
    again; with a new key it is paired, and the copies converge."""
    sim = three_paired(seed)
    sim.cut(1)
    assert sim.remove(0, 1)
    sim.join(1)
    assert sim.copies[1].inside  # untold
    assert not sim.pair_live(0, 1)
    pa, pb = sim.last
    assert pa.ended == pb.ended == pairing.NOT_PAIRED
    assert not sim.copies[1].inside and sim.copies[1].view().notice(sim.copies[1].fp)
    assert not sim.pair_live(0, 1)  # told now, its old key: removed, never introduced again
    assert sim.last[0].ended == pairing.REMOVED and sim.last[0].farewell
    sim.rekey(1)
    assert sim.pair_live(0, 1), sim.log[-1]
    v = settled(sim)
    assert v.agreed and v.inside == frozenset(range(3)) and not v.stranded


def test_a_newcomer_holding_this_library_joins_and_one_holding_another_is_refused():
    sim = Sim(4, seed=4)
    assert sim.pair_live(0, 1)
    assert sim.pair_live(0, 2, empty=False)  # its folder holds this library: joins, unfilled
    assert sim.last[0].outcome == pairing.Outcome(
        pairing.Kind.JOIN, False, False, False, sim.copies[0].records.library
    )
    assert not sim.pair_live(0, 3, empty=False, library=computer_id(77))
    assert sim.last[0].ended == pairing.ANOTHER_LIBRARY and sim.copies[3].records is None
    v = settled(sim)
    assert v.inside == frozenset({0, 1, 2}) and v.agreed


@pytest.mark.parametrize("cut", ["records", "joined"])
def test_the_introducer_keeps_the_introduction_whether_or_not_the_newcomer_gets_it(cut):
    """A8.8 step 6: the introducer keeps its records as it signs them, before they reach the
    newcomer; a connection cut before they arrive leaves the newcomer as it was, the introducer
    holding it; cut before `joined`, the newcomer is paired too. Pairing again adds nothing."""
    sim = Sim(2, seed=11)
    assert not sim.pair_live(0, 1, cut=cut)
    pa, pb = sim.last
    assert pa.ended == "connection lost" and pa.records is not None and sim.holds_in(0, 1)
    assert pa.ending.kept
    assert (sim.copies[1].records is None) is (cut == "records")
    before = len(sim.copies[0].records)
    assert sim.pair_live(0, 1)
    intros = [r for r in sim.copies[0].records if r.kind == "introduction"]
    assert len(intros) == 1 and len(sim.copies[0].records) >= before


# ---------- a copy left alone in its cluster (review of S2, finding 4; option A)


def test_a_copy_left_alone_pairs_into_its_own_cluster_and_still_tells_the_one_it_removed():
    """t06: Desktop and Laptop paired; Laptop away when Desktop unpairs it; Desktop, alone in its
    cluster, then pairs Studio-PC. It founded a new cluster and dropped the removal it owed, and
    Laptop held itself in, untold. Now Desktop introduces Studio-PC into the cluster it has, the
    removal stays owed and is delivered when they meet: no one stranded, no removal unheard."""
    sim = Sim(3, seed=4)
    assert sim.pair_live(0, 1)
    c1 = sim.copies[0].records.cluster
    sim.cut(1)
    assert sim.remove(0, 1)
    assert sim.pair_live(0, 2)
    assert sim.last[0].outcome.kind is pairing.Kind.JOIN and not sim.last[0].outcome.founds
    assert sim.copies[0].records.cluster == c1 == sim.copies[2].records.cluster
    sim.join(1)
    sim.heal()
    laptop = sim.copies[1]
    assert not laptop.inside and laptop.view().notice(laptop.fp).kind == cluster.REMOVED
    assert not sim.gaps()
    assert sim.verdict().inside == frozenset({0, 2}) and sim.verdict().agreed


@pytest.mark.parametrize("seed", range(3))
def test_a_copy_left_alone_joining_another_cluster_keeps_its_removals_aside_and_delivers_them(seed):
    """Desktop unpairs Laptop while it is away, then, alone, joins Studio-PC and Media-PC's
    cluster (they are in it together). Its old cluster is kept aside, only for the removal it
    owes: Laptop, calling it, is refused with the removal and told, and Desktop's own calls to
    Laptop go on until it is delivered."""
    sim = Sim(4, seed=seed)
    assert sim.pair_live(0, 1) and sim.pair_live(2, 3)
    old = sim.copies[0].records.cluster
    sim.cut(1)
    assert sim.remove(0, 1)
    assert sim.pair_live(2, 0, empty=False)
    pa, pb = sim.last
    assert pa.outcome.kind is pairing.Kind.JOIN and pa.outcome.caller_introduces is False
    (aside,) = sim.copies[0].aside
    assert sim.copies[0].records.cluster != old and aside.records.cluster == old
    owed = aside.owed(sim.copies[0].computer, sim.copies[0].delivered)
    assert [d.computer for d in owed] == [sim.copies[1].computer]
    sim.join(1)
    sim.heal()
    laptop = sim.copies[1]
    assert not laptop.inside and laptop.view().notice(laptop.fp).kind == cluster.REMOVED
    assert sim.copies[0].aside == ()  # delivered: no longer kept
    v = sim.verdict()
    assert v.inside == frozenset({0, 2, 3}) and v.agreed and not sim.gaps()


def test_two_joins_keep_both_clusters_aside_until_each_removal_is_delivered():
    """b04 part A (re-review of S2, finding 3): Desktop, alone in C1 owing Laptop a removal, joins
    X; then, alone in X owing Studio-PC and Media-PC theirs, joins Y. Only X was kept aside, so
    C1's removal was lost and Laptop held itself in, never told. Both are kept now, each dropped
    once its removals are delivered, and every removed computer is told."""
    sim = Sim(6, seed=7)
    d, lap, s, mini, off, srv = range(6)
    assert sim.pair_live(d, lap)
    c1 = sim.copies[d].records.cluster
    sim.cut(lap)
    assert sim.remove(d, lap)
    assert sim.pair_live(s, mini) and sim.pair_live(s, d, empty=False)
    x = sim.copies[d].records.cluster
    sim.cut(s)
    sim.cut(mini)
    assert sim.remove(d, s) and sim.remove(d, mini)
    assert sim.pair_live(off, srv) and sim.pair_live(off, d, empty=False)
    assert [a.records.cluster for a in sim.copies[d].aside] == [c1, x]
    for n in (lap, s, mini):
        sim.join(n)
    sim.heal()
    for n in (lap, s, mini):
        c = sim.copies[n]
        assert not c.inside and c.view().notice(c.fp).kind == cluster.REMOVED
    assert sim.copies[d].aside == () and not sim.gaps()
    assert sim.verdict().inside == frozenset({d, off, srv})
