/**
 * Campus Flow 3D - Capsule Avatar Agents, 4-State FSM & Waypoint Graph
 * States: ENTERING -> STAYING -> MOVING -> EXITED
 *
 * Waypoint Graph:
 *   - Room door nodes (x = Z.dx, z = Z.zd, inner Z.zi, outer Z.zo)
 *   - 2 directional corridor lanes: westbound z=11.1, eastbound z=11.9
 *   - Building exit at right end of corridor: x = 41.6
 */

import { ZONES, getZoneIndexAt } from "../scene/campusScene.js";

export const AGENT_STATE = {
    ENTERING: "ENTERING",
    STAYING: "STAYING",
    MOVING: "MOVING",
    NOISE: "NOISE",
    EXITED: "EXITED",
};

const STATE_COLORS = {
    ENTERING: 0x0ea5e9,
    STAYING: 0x16a34a,
    MOVING: 0xf59e0b,
    NOISE: 0xef4444,
    EXITED: 0x94a3b8,
};

function hashStudent(id) {
    let h = 2166136261;
    const str = String(id);
    for (let i = 0; i < str.length; i++) {
        h ^= str.charCodeAt(i);
        h = Math.imul(h, 16777619);
    }
    return h >>> 0;
}

export function createAgentManager(scene, seating) {
    const T = window.THREE;
    const students = [];
    const byId = new Map();
    let seqId = 1;
    let colorByState = true;

    // Shared low-poly capsule geometries for 60fps
    const bodyGeo = new T.CylinderGeometry(0.19, 0.19, 0.62, 10);
    const capTopGeo = new T.SphereGeometry(0.19, 10, 8);
    const capBotGeo = new T.SphereGeometry(0.19, 10, 8);
    const headGeo = new T.SphereGeometry(0.15, 10, 8);

    // Illustrative collision-free seat assignment: deterministic hash probe across unoccupied seats only.
    function pickDeterministicSeat(zi, studentId) {
        const roomSeats = seating.seatsByZone[zi] || [];
        if (!roomSeats.length) return null;
        const start = hashStudent(studentId) % roomSeats.length;
        for (let offset = 0; offset < roomSeats.length; offset += 1) {
            const candidate = roomSeats[(start + offset) % roomSeats.length];
            if (!candidate.occ) return candidate;
        }
        return null;
    }

    function createAvatar(studentId) {
        const group = new T.Group();
        const bodyGroup = new T.Group();
        const shirt = new T.Color().setHSL((hashStudent(studentId) % 360) / 360, 0.55, 0.5);

        const bodyMat = new T.MeshStandardMaterial({
            color: colorByState ? STATE_COLORS.ENTERING : shirt,
            roughness: 0.65,
            transparent: true,
            opacity: 1,
        });
        const headMat = new T.MeshStandardMaterial({
            color: 0xe2b89b,
            roughness: 0.75,
            transparent: true,
            opacity: 1,
        });

        // Capsule torso + hemispheres + head
        const cyl = new T.Mesh(bodyGeo, bodyMat);
        cyl.position.y = 0.72;
        cyl.castShadow = true;

        const topCap = new T.Mesh(capTopGeo, bodyMat);
        topCap.position.y = 1.03;

        const botCap = new T.Mesh(capBotGeo, bodyMat);
        botCap.position.y = 0.41;

        const head = new T.Mesh(headGeo, headMat);
        head.position.y = 1.36;
        head.castShadow = true;

        bodyGroup.add(cyl, topCap, botCap, head);
        group.add(bodyGroup);
        scene.add(group);

        const stu = {
            id: studentId,
            group,
            bodyGroup,
            bodyMat,
            headMat,
            shirt,
            state: AGENT_STATE.ENTERING,
            seat: null,
            path: [],
            speed: 1.85 + (hashStudent(studentId) % 40) * 0.015,
            phase: (hashStudent(studentId) % 628) / 100,
            targetRot: 0,
            sitBlend: 0, // 0 = standing, 1 = seated
            fadeAlpha: 1,
        };
        students.push(stu);
        byId.set(studentId, stu);
        return stu;
    }

    function applyStateVisual(stu, nextState) {
        stu.state = nextState;
        const col = colorByState ? STATE_COLORS[nextState] : stu.shirt;
        stu.bodyMat.color.set(col);
    }

    function releaseSeat(stu) {
        if (stu.seat) {
            seating.setSeatOccupied(stu.seat, false);
            stu.seat.occ = null;
            stu.seat = null;
        }
    }

    function removeStudent(stu) {
        releaseSeat(stu);
        scene.remove(stu.group);
        stu.bodyMat.dispose();
        stu.headMat.dispose();
        byId.delete(stu.id);
        const idx = students.indexOf(stu);
        if (idx >= 0) students.splice(idx, 1);
    }

    function assignSeatAndPath(stu, targetZi, startFromDoor) {
        const seat = pickDeterministicSeat(targetZi, stu.id);
        if (!seat) return false;
        const Z = ZONES[targetZi];
        seat.occ = stu;
        stu.seat = seat;
        stu.sitBlend = 0;
        stu.bodyGroup.position.y = 0;

        const laneOffset = ((hashStudent(stu.id) % 5) - 2) * 0.1;
        if (startFromDoor) {
            stu.group.position.set(Z.dx, 0, Z.zo);
            stu.path = [{ x: Z.dx, y: 0, z: Z.zd }, ...seat.path];
            applyStateVisual(stu, AGENT_STATE.ENTERING);
        } else {
            const curX = stu.group.position.x;
            const eastbound = Z.dx >= curX;
            const laneZ = (eastbound ? 11.9 : 11.1) + laneOffset;
            stu.path = [
                { x: curX, y: 0, z: laneZ },
                { x: Z.dx, y: 0, z: laneZ },
                { x: Z.dx, y: 0, z: Z.zo },
                { x: Z.dx, y: 0, z: Z.zd },
                ...seat.path,
            ];
        }
        return true;
    }

    function sendToRoom(stu, targetZi) {
        const oldSeat = stu.seat;
        if (oldSeat && oldSeat.zi === targetZi) return;

        const seat = pickDeterministicSeat(targetZi, stu.id);
        if (!seat) return;

        const destZ = ZONES[targetZi];
        const laneOffset = ((hashStudent(stu.id) % 5) - 2) * 0.1;

        let exitWaypoints = [];
        let originX = stu.group.position.x;
        if (oldSeat) {
            const origZ = ZONES[oldSeat.zi];
            originX = origZ.dx;
            exitWaypoints = [...oldSeat.path]
                .reverse()
                .concat([
                    { x: origZ.dx, y: 0, z: origZ.zd },
                    { x: origZ.dx, y: 0, z: origZ.zo },
                ]);
            releaseSeat(stu);
        }

        const eastbound = destZ.dx >= originX;
        const laneZ = (eastbound ? 11.9 : 11.1) + laneOffset;

        seat.occ = stu;
        stu.seat = seat;
        stu.sitBlend = 0;
        stu.bodyGroup.position.y = 0;
        applyStateVisual(stu, AGENT_STATE.MOVING);
        stu.path = [
            ...exitWaypoints,
            { x: originX, y: 0, z: laneZ },
            { x: destZ.dx, y: 0, z: laneZ },
            { x: destZ.dx, y: 0, z: destZ.zo },
            { x: destZ.dx, y: 0, z: destZ.zd },
            ...seat.path,
        ];
    }

    function sendToExit(stu) {
        if (stu.state === AGENT_STATE.EXITED) return;
        const oldSeat = stu.seat;
        const laneOffset = ((hashStudent(stu.id) % 5) - 2) * 0.1;
        const laneZ = 11.9 + laneOffset;

        let exitWaypoints = [];
        let originX = stu.group.position.x;
        if (oldSeat) {
            const origZ = ZONES[oldSeat.zi];
            originX = origZ.dx;
            exitWaypoints = [...oldSeat.path]
                .reverse()
                .concat([
                    { x: origZ.dx, y: 0, z: origZ.zd },
                    { x: origZ.dx, y: 0, z: origZ.zo },
                ]);
            releaseSeat(stu);
        }

        stu.sitBlend = 0;
        stu.bodyGroup.position.y = 0;
        applyStateVisual(stu, AGENT_STATE.MOVING);
        stu.path = [
            ...exitWaypoints,
            { x: originX, y: 0, z: laneZ },
            { x: 41.6, y: 0, z: laneZ },
        ];
        stu.willExit = true;
    }

    function seedInitialOccupancy(rooms) {
        [...students].forEach(removeStudent);
        rooms.forEach((rm) => {
            const zi = ZONES.findIndex((z) => z.id === rm.room_id || z.name === rm.zone);
            if (zi < 0) return;
            const targetCount = Math.min(ZONES[zi].cap, Math.max(0, rm.current || 0));
            for (let k = 0; k < targetCount; k++) {
                const sid = `S-${seqId++}`;
                const seat = pickDeterministicSeat(zi, sid);
                if (!seat) break;
                const stu = createAvatar(sid);
                stu.seat = seat;
                seat.occ = stu;
                stu.group.position.set(seat.x, seat.y, seat.z);
                stu.group.rotation.y = seat.rot;
                stu.sitBlend = 1;
                stu.bodyGroup.position.y = -0.34;
                applyStateVisual(stu, AGENT_STATE.STAYING);
                seating.setSeatOccupied(seat, true);
            }
        });
    }

    function spawnFromEntrance(targetZi, studentId) {
        const sid = studentId || `S-${seqId++}`;
        if (byId.has(sid)) return byId.get(sid);
        const Z = ZONES[targetZi];
        const seat = pickDeterministicSeat(targetZi, sid);
        if (!seat) return null;

        const stu = createAvatar(sid);
        const laneOffset = ((hashStudent(sid) % 5) - 2) * 0.1;
        const laneZ = 11.1 + laneOffset;
        stu.group.position.set(41.4, 0, laneZ);
        seat.occ = stu;
        stu.seat = seat;
        applyStateVisual(stu, AGENT_STATE.MOVING);
        stu.path = [
            { x: Z.dx, y: 0, z: laneZ },
            { x: Z.dx, y: 0, z: Z.zo },
            { x: Z.dx, y: 0, z: Z.zd },
            ...seat.path,
        ];
        return stu;
    }

    function spawnAtDoor(targetZi, studentId) {
        const sid = studentId || `S-${seqId++}`;
        if (byId.has(sid)) return byId.get(sid);
        const stu = createAvatar(sid);
        if (!assignSeatAndPath(stu, targetZi, true)) {
            removeStudent(stu);
            return null;
        }
        return stu;
    }

    function sendToCorridor(stu) {
        if (!stu || stu.state === AGENT_STATE.EXITED) return;
        const oldSeat = stu.seat;
        const laneOffset = ((hashStudent(stu.id) % 5) - 2) * 0.12;
        const laneZ = 11.5 + laneOffset;
        let exitWaypoints = [];
        let originX = stu.group.position.x;

        if (oldSeat) {
            const origZ = ZONES[oldSeat.zi];
            originX = origZ.dx;
            exitWaypoints = [...oldSeat.path]
                .reverse()
                .concat([
                    { x: origZ.dx, y: 0, z: origZ.zd },
                    { x: origZ.dx, y: 0, z: origZ.zo },
                ]);
            releaseSeat(stu);
        }
        stu.sitBlend = 0;
        stu.bodyGroup.position.y = 0;
        applyStateVisual(stu, AGENT_STATE.MOVING);
        const targetX = Math.max(4, Math.min(36, originX + (Math.random() < 0.5 ? -4 : 4)));
        stu.path = [
            ...exitWaypoints,
            { x: originX, y: 0, z: laneZ },
            { x: targetX, y: 0, z: laneZ },
        ];
    }

    function spawnCorridorNoise(studentId) {
        const sid = studentId || `N-${seqId++}`;
        if (byId.has(sid)) return;
        const stu = createAvatar(sid);
        const laneZ = 11.1 + Math.random() * 0.8;
        const fromLeft = Math.random() < 0.5;
        stu.group.position.set(fromLeft ? 1.5 : 39.5, 0, laneZ);
        applyStateVisual(stu, AGENT_STATE.NOISE);
        stu.willExit = true;
        stu.speed = 2.4;
        stu.path = [{ x: fromLeft ? 41.2 : 0.8, y: 0, z: laneZ }];
    }

    function reconcileOccupancy(rooms, visits = []) {
        rooms.forEach((rm) => {
            const zi = ZONES.findIndex((z) => z.id === rm.room_id || z.name === rm.zone);
            if (zi < 0) return;
            const target = Math.min(ZONES[zi].cap, Math.max(0, rm.current || 0));
            const activeInRoom = Array.isArray(visits)
                ? visits.filter((v) => v.room_id === rm.room_id && v.active).length
                : 0;
            const keepTarget = Math.min(ZONES[zi].cap, Math.max(target, activeInRoom));
            const assigned = students.filter(
                (s) => s.seat && s.seat.zi === zi && s.state !== AGENT_STATE.EXITED && !s.willExit
            );

            if (assigned.length < target) {
                const diff = target - assigned.length;
                for (let i = 0; i < diff; i++) {
                    if (diff > 14 && i < diff - 8) {
                        // Seat initial bulk directly while letting up to 8-14 walk in through doors
                        const sid = `S-${seqId++}`;
                        const seat = pickDeterministicSeat(zi, sid);
                        if (!seat) break;
                        const stu = createAvatar(sid);
                        stu.seat = seat;
                        seat.occ = stu;
                        stu.group.position.set(seat.x, seat.y, seat.z);
                        stu.group.rotation.y = seat.rot;
                        stu.sitBlend = 1;
                        stu.bodyGroup.position.y = -0.34;
                        applyStateVisual(stu, AGENT_STATE.STAYING);
                        seating.setSeatOccupied(seat, true);
                    } else {
                        spawnAtDoor(zi);
                    }
                }
            } else if (assigned.length > keepTarget) {
                const diff = assigned.length - keepTarget;
                const seated = assigned.filter((s) => s.state === AGENT_STATE.STAYING);
                for (let i = 0; i < diff && i < seated.length; i++) {
                    sendToExit(seated[i]);
                }
            }
        });
    }

    function handleMovementEvent(ev) {
        const sid = ev.student_hash || `S-${seqId++}`;
        const toZi = ZONES.findIndex((z) => z.name === ev.to_zone || z.id === ev.to_zone);
        const existing = byId.get(sid);

        if (ev.to_zone === "Exit") {
            if (existing) sendToExit(existing);
            return;
        }
        if (ev.to_zone === "Corridor") {
            if (existing) {
                sendToCorridor(existing);
            } else {
                spawnCorridorNoise(sid);
            }
            return;
        }
        if (toZi >= 0) {
            if (existing) {
                sendToRoom(existing, toZi);
            } else {
                spawnFromEntrance(toZi, sid);
            }
        }
    }

    function triggerClassChangeBurst(onLog) {
        const seated = students.filter((s) => s.state === AGENT_STATE.STAYING);
        const count = Math.min(10, seated.length);
        for (let k = 0; k < count; k++) {
            const stu = seated[k];
            const oldZi = stu.seat.zi;
            setTimeout(() => {
                if (!byId.has(stu.id) || stu.state !== AGENT_STATE.STAYING) return;
                const candidates = ZONES.map((_, i) => i).filter(
                    (i) => i !== oldZi && seating.seatsByZone[i].some((q) => !q.occ)
                );
                if (candidates.length > 0 && Math.random() < 0.7) {
                    const destZi = candidates[Math.floor(Math.random() * candidates.length)];
                    sendToRoom(stu, destZi);
                    if (onLog) {
                        onLog({
                            student_hash: stu.id,
                            from_zone: ZONES[oldZi].name,
                            to_zone: ZONES[destZi].name,
                            ap_id: ZONES[destZi].apIds[0],
                            ts: Math.floor(Date.now() / 1000),
                        });
                    }
                } else {
                    sendToExit(stu);
                    if (onLog) {
                        onLog({
                            student_hash: stu.id,
                            from_zone: ZONES[oldZi].name,
                            to_zone: "Exit",
                            ap_id: "AP_CORR",
                            ts: Math.floor(Date.now() / 1000),
                        });
                    }
                }
            }, k * 240);
        }
    }

    function stepSimulationCycle(onLog) {
        const seated = students.filter((s) => s.state === AGENT_STATE.STAYING);
        if (seated.length > 15 && Math.random() < 0.55) {
            const stu = seated[Math.floor(Math.random() * seated.length)];
            const oldZi = stu.seat.zi;
            const candidates = ZONES.map((_, i) => i).filter(
                (i) => i !== oldZi && seating.seatsByZone[i].some((q) => !q.occ)
            );
            if (candidates.length > 0 && Math.random() < 0.65) {
                const destZi = candidates[Math.floor(Math.random() * candidates.length)];
                sendToRoom(stu, destZi);
                if (onLog) {
                    onLog({
                        student_hash: stu.id,
                        from_zone: ZONES[oldZi].name,
                        to_zone: ZONES[destZi].name,
                        ap_id: ZONES[destZi].apIds[0],
                        ts: Math.floor(Date.now() / 1000),
                    });
                }
            } else {
                sendToExit(stu);
                if (onLog) {
                    onLog({
                        student_hash: stu.id,
                        from_zone: ZONES[oldZi].name,
                        to_zone: "Exit",
                        ap_id: "AP_CORR",
                        ts: Math.floor(Date.now() / 1000),
                    });
                }
            }
        } else if (students.length < 130) {
            const freeZones = ZONES.map((_, i) => i).filter((i) =>
                seating.seatsByZone[i].some((q) => !q.occ)
            );
            if (freeZones.length > 0) {
                const zi = freeZones[Math.floor(Math.random() * freeZones.length)];
                const stu = spawnFromEntrance(zi);
                if (stu && onLog) {
                    onLog({
                        student_hash: stu.id,
                        from_zone: "Corridor",
                        to_zone: ZONES[zi].name,
                        ap_id: ZONES[zi].apIds[0],
                        ts: Math.floor(Date.now() / 1000),
                    });
                }
            }
        }
    }

    function update(dt, elapsedSec) {
        for (let i = students.length - 1; i >= 0; i--) {
            const stu = students[i];

            if (stu.state === AGENT_STATE.EXITED) {
                stu.fadeAlpha -= dt * 1.4;
                stu.bodyMat.opacity = Math.max(0, stu.fadeAlpha);
                stu.headMat.opacity = Math.max(0, stu.fadeAlpha);
                if (stu.fadeAlpha <= 0) {
                    removeStudent(stu);
                }
                continue;
            }

            if (stu.path.length > 0) {
                const wp = stu.path[0];
                const dx = wp.x - stu.group.position.x;
                const dy = (wp.y || 0) - stu.group.position.y;
                const dz = wp.z - stu.group.position.z;
                const distXZ = Math.hypot(dx, dz);
                const step = stu.speed * dt;

                // Switch to ENTERING color once inside target room doorway
                if (stu.seat && stu.state === AGENT_STATE.MOVING && !stu.willExit) {
                    const curZi = getZoneIndexAt(stu.group.position.x, stu.group.position.z);
                    if (curZi === stu.seat.zi) {
                        applyStateVisual(stu, AGENT_STATE.ENTERING);
                    }
                }

                if (distXZ <= step) {
                    stu.group.position.x = wp.x;
                    stu.group.position.y = wp.y || 0;
                    stu.group.position.z = wp.z;
                    stu.path.shift();

                    if (stu.path.length === 0) {
                        if (stu.willExit) {
                            applyStateVisual(stu, AGENT_STATE.EXITED);
                        } else if (stu.seat) {
                            applyStateVisual(stu, AGENT_STATE.STAYING);
                            seating.setSeatOccupied(stu.seat, true);
                        }
                    }
                } else {
                    stu.group.position.x += (dx / distXZ) * step;
                    stu.group.position.y += dy * Math.min(1, dt * 8);
                    stu.group.position.z += (dz / distXZ) * step;
                    stu.targetRot = Math.atan2(dx, dz);
                }
                // Subtle walking bob
                stu.bodyGroup.position.y = Math.abs(Math.sin(elapsedSec * 9 + stu.phase)) * 0.05;
            } else if (stu.state === AGENT_STATE.STAYING && stu.seat) {
                // Smooth short sitting lowering animation
                if (stu.sitBlend < 1) {
                    stu.sitBlend = Math.min(1, stu.sitBlend + dt * 3.5);
                    stu.bodyGroup.position.y = -0.34 * stu.sitBlend;
                }
            }

            // Smooth facing rotation
            const desiredRot =
                stu.path.length === 0 && stu.seat ? stu.seat.rot : stu.targetRot;
            let diff = desiredRot - stu.group.rotation.y;
            diff = Math.atan2(Math.sin(diff), Math.cos(diff));
            stu.group.rotation.y += diff * Math.min(1, dt * 10);
        }
    }

    function setColorByState(enabled) {
        colorByState = enabled;
        students.forEach((s) => applyStateVisual(s, s.state));
    }

    function getCountsPerZone() {
        const counts = [0, 0, 0, 0, 0, 0];
        students.forEach((s) => {
            if (s.state === AGENT_STATE.EXITED) return;
            if (s.state === AGENT_STATE.STAYING && s.seat) {
                counts[s.seat.zi]++;
            } else {
                const zi = getZoneIndexAt(s.group.position.x, s.group.position.z);
                counts[zi]++;
            }
        });
        return counts;
    }

    function getRandomMovingStudent() {
        const moving = students.filter((s) => s.path.length > 0 && s.state !== AGENT_STATE.EXITED);
        if (!moving.length) return null;
        return moving[Math.floor(Math.random() * moving.length)];
    }

    return {
        students,
        seedInitialOccupancy,
        reconcileOccupancy,
        handleMovementEvent,
        triggerClassChangeBurst,
        stepSimulationCycle,
        update,
        setColorByState,
        getCountsPerZone,
        getRandomMovingStudent,
    };
}
