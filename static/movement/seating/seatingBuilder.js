/**
 * Campus Flow 3D - InstancedMesh Seating & Furniture Builder
 * Exact seat counts per room matching capacities:
 *   Room 101: 6x10 = 60 desks/chairs facing top whiteboard
 *   Room 102: 6x10 = 60 desks/chairs facing top whiteboard
 *   Room 103: 5x9  = 45 desks/chairs facing top whiteboard
 *   Lab 1:    4 workbenches (2x2), 5 stools per long side = 40 stools + monitors
 *   Hall:     6 curved tiered rows (12,14,16,18,20,20 = 100 seats) facing rear stage
 *
 * Empty seat = light grey (#cbd5e1), Occupied seat = green (#16a34a).
 */

import { ZONES } from "../scene/campusScene.js";

export const ROOM_INVENTORY = Object.freeze({
    desks: 165,
    seats: 305,
    backrests: 265,
    monitors: 40,
});
export const TOTAL_COMPONENT_INSTANCES =
    ROOM_INVENTORY.desks +
    ROOM_INVENTORY.seats +
    ROOM_INVENTORY.backrests +
    ROOM_INVENTORY.monitors;

const EMPTY_COLOR_HEX = 0xcbd5e1;
const OCCUPIED_COLOR_HEX = 0x16a34a;

export function buildCampusSeating(scene, addBox) {
    const T = window.THREE;
    const seatsByZone = ZONES.map(() => []);
    const allDesks = [];
    const allChairs = [];
    const allBacks = [];
    const allBenches = [];
    const allMonitors = [];

    function registerSeat(zi, x, y, z, rot, path, hasBack) {
        const seat = {
            zi,
            index: allChairs.length,
            x,
            y,
            z,
            rot,
            path,
            occ: null,
        };
        seatsByZone[zi].push(seat);
        allChairs.push(seat);
        if (hasBack) allBacks.push(seat);
        return seat;
    }

    // 1. Classrooms: R101 (6x10=60), R102 (6x10=60), R103 (5x9=45)
    [
        [0, 6, 10, 1.0, 1.22],
        [1, 6, 10, 1.0, 1.22],
        [2, 5, 9, 1.28, 1.42],
    ].forEach(([zi, rows, cols, sp, rowStep]) => {
        const Z = ZONES[zi];
        const nl = Math.floor(cols / 2);

        // Whiteboard + teacher podium at top wall
        addBox(5.2, 1.05, 0.06, Z.cx, 1.05, 0.22, 0xffffff);
        addBox(1.5, 0.75, 0.55, Z.cx, 0.37, 1.2, 0x9c7a55);

        for (let r = 0; r < rows; r++) {
            const rz = 2.4 + r * rowStep;
            for (let c = 0; c < cols; c++) {
                const x = Z.cx + (c < nl ? -0.95 - (nl - 1 - c) * sp : 0.95 + (c - nl) * sp);
                allDesks.push({ x, z: rz });
                registerSeat(
                    zi,
                    x,
                    0,
                    rz + 0.56,
                    Math.PI,
                    [
                        { x: Z.dx, y: 0, z: Z.zi },
                        { x: Z.dx, y: 0, z: rz + 0.86 },
                        { x, y: 0, z: rz + 0.86 },
                        { x, y: 0, z: rz + 0.56 },
                    ],
                    true
                );
            }
        }
    });

    // 2. Lab 1: 4 long workbenches (2x2), 5 stools per long side = 40 stools + monitors
    [
        [5.2, 16.5],
        [14.8, 16.5],
        [5.2, 20.6],
        [14.8, 20.6],
    ].forEach(([bx, bz]) => {
        allBenches.push({ x: bx, z: bz });
        for (let i = 0; i < 5; i++) {
            const x = bx - 2.3 + i * 1.15;
            [
                [-1, 0],
                [1, Math.PI],
            ].forEach(([sd, rot]) => {
                const z = bz + sd * 0.95;
                const laneZ = z + sd * 0.72;
                registerSeat(
                    3,
                    x,
                    0,
                    z,
                    rot,
                    [
                        { x: 10, y: 0, z: 13.8 },
                        { x: 10, y: 0, z: laneZ },
                        { x, y: 0, z: laneZ },
                        { x, y: 0, z },
                    ],
                    false
                );
                allMonitors.push({ x, z: bz + sd * 0.24, rot });
            });
        }
    });

    // 3. Hall: Auditorium stage + 6 curved tiered rows (12, 14, 16, 18, 20, 20 = 100 seats)
    const hallCenterX = 30;
    const hallStageZ = 23.2;
    addBox(12.4, 0.36, 1.7, hallCenterX, 0.18, hallStageZ, 0x6b5b4b);
    addBox(8.2, 2.0, 0.1, hallCenterX, 1.45, 23.82, 0xffffff);

    const hallRowHalfCounts = [6, 7, 8, 9, 10, 10]; // x2 = 12,14,16,18,20,20
    hallRowHalfCounts.forEach((halfN, k) => {
        const radius = 3.5 + k * 1.02;
        const aisleRadius = radius + 0.5;
        const tierY = k * 0.16;

        // Tiered curved riser steps beneath each row (approximated by segmented arcs)
        if (k > 0) {
            const segs = 12;
            const stepMat = new T.MeshStandardMaterial({ color: 0xd1c4c1, roughness: 0.9 });
            for (let s = 0; s < segs; s++) {
                const a0 = (-64 + (128 * s) / segs) * (Math.PI / 180);
                const a1 = (-64 + (128 * (s + 1)) / segs) * (Math.PI / 180);
                const am = (a0 + a1) / 2;
                const segLen = radius * Math.abs(a1 - a0) + 0.15;
                const riser = new T.Mesh(new T.BoxGeometry(segLen, tierY, 0.92), stepMat);
                riser.position.set(
                    hallCenterX + radius * Math.sin(am),
                    tierY / 2,
                    hallStageZ - radius * Math.cos(am)
                );
                riser.rotation.y = -am;
                riser.receiveShadow = true;
                scene.add(riser);
            }
        }

        [-1, 1].forEach((side) => {
            for (let i = 0; i < halfN; i++) {
                const th = ((8 + (54 * i) / (halfN - 1)) * Math.PI) / 180;
                const x = hallCenterX + side * radius * Math.sin(th);
                const z = hallStageZ - radius * Math.cos(th);
                const path = [
                    { x: hallCenterX, y: 0, z: 13.8 },
                    { x: hallCenterX, y: tierY, z: hallStageZ - aisleRadius },
                ];
                for (let a = 0; a <= th; a += 0.16) {
                    path.push({
                        x: hallCenterX + side * aisleRadius * Math.sin(a),
                        y: tierY,
                        z: hallStageZ - aisleRadius * Math.cos(a),
                    });
                }
                path.push({ x, y: tierY, z });
                registerSeat(4, x, tierY, z, Math.atan2(hallCenterX - x, hallStageZ - z), path, true);
            }
        });
    });

    // Helper for static InstancedMeshes
    function createInstanced(geo, color, list, transformFn) {
        const mesh = new T.InstancedMesh(
            geo,
            new T.MeshStandardMaterial({ color, roughness: 0.72 }),
            list.length
        );
        const dummy = new T.Object3D();
        list.forEach((item, i) => {
            dummy.rotation.set(0, 0, 0);
            transformFn(dummy, item);
            dummy.updateMatrix();
            mesh.setMatrixAt(i, dummy.matrix);
        });
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        scene.add(mesh);
        return mesh;
    }

    // Static classroom desks, bench tops, monitors, chair stems
    createInstanced(new T.BoxGeometry(0.84, 0.05, 0.48), 0xc2986b, allDesks, (o, a) => {
        o.position.set(a.x, 0.74, a.z);
    });
    createInstanced(new T.BoxGeometry(0.78, 0.7, 0.04), 0x947350, allDesks, (o, a) => {
        o.position.set(a.x, 0.36, a.z - 0.21);
    });
    createInstanced(new T.BoxGeometry(5.8, 0.08, 1.15), 0xe2e8f0, allBenches, (o, a) => {
        o.position.set(a.x, 0.78, a.z);
    });
    createInstanced(new T.BoxGeometry(5.4, 0.76, 0.1), 0x94a3b8, allBenches, (o, a) => {
        o.position.set(a.x, 0.38, a.z);
    });
    createInstanced(new T.BoxGeometry(0.42, 0.28, 0.04), 0x1e293b, allMonitors, (o, a) => {
        o.position.set(a.x, 1.08, a.z);
        o.rotation.y = a.rot;
    });
    createInstanced(new T.BoxGeometry(0.06, 0.2, 0.06), 0x475569, allMonitors, (o, a) => {
        o.position.set(a.x, 0.92, a.z);
    });
    createInstanced(new T.BoxGeometry(0.06, 0.44, 0.06), 0x64748b, allChairs, (o, a) => {
        o.position.set(a.x, a.y + 0.22, a.z);
    });

    // Dynamic color-instanced seat cushions & chair backs (Empty=light grey, Occupied=green)
    const seatGeo = new T.BoxGeometry(0.42, 0.06, 0.42);
    const seatMat = new T.MeshStandardMaterial({ color: 0xffffff, roughness: 0.65 });
    const seatMesh = new T.InstancedMesh(seatGeo, seatMat, allChairs.length);
    seatMesh.castShadow = true;
    seatMesh.receiveShadow = true;

    const dummy = new T.Object3D();
    const emptyColor = new T.Color(EMPTY_COLOR_HEX);
    const occupiedColor = new T.Color(OCCUPIED_COLOR_HEX);

    allChairs.forEach((s, i) => {
        dummy.rotation.set(0, s.rot, 0);
        dummy.position.set(s.x, s.y + 0.45, s.z);
        dummy.updateMatrix();
        seatMesh.setMatrixAt(i, dummy.matrix);
        seatMesh.setColorAt(i, emptyColor);
    });
    seatMesh.instanceColor.needsUpdate = true;
    scene.add(seatMesh);

    const backGeo = new T.BoxGeometry(0.42, 0.38, 0.05);
    const backMat = new T.MeshStandardMaterial({ color: 0xffffff, roughness: 0.65 });
    const backMesh = new T.InstancedMesh(backGeo, backMat, allBacks.length);
    backMesh.castShadow = true;
    backMesh.receiveShadow = true;

    const seatToBackIndex = new Map();
    allBacks.forEach((s, bi) => {
        seatToBackIndex.set(s.index, bi);
        dummy.rotation.set(0, s.rot, 0);
        dummy.position.set(
            s.x - Math.sin(s.rot) * 0.19,
            s.y + 0.67,
            s.z - Math.cos(s.rot) * 0.19
        );
        dummy.updateMatrix();
        backMesh.setMatrixAt(bi, dummy.matrix);
        backMesh.setColorAt(bi, emptyColor);
    });
    backMesh.instanceColor.needsUpdate = true;
    scene.add(backMesh);

    function setSeatOccupied(seat, isOccupied) {
        const col = isOccupied ? occupiedColor : emptyColor;
        seatMesh.setColorAt(seat.index, col);
        seatMesh.instanceColor.needsUpdate = true;
        const bi = seatToBackIndex.get(seat.index);
        if (bi !== undefined) {
            backMesh.setColorAt(bi, col);
            backMesh.instanceColor.needsUpdate = true;
        }
    }

    const builtTotal = allDesks.length + allChairs.length + allBacks.length + allMonitors.length;
    if (builtTotal !== TOTAL_COMPONENT_INSTANCES) {
        console.warn(`Seating inventory mismatch: built=${builtTotal}, expected=${TOTAL_COMPONENT_INSTANCES}`);
    }

    return {
        seatsByZone,
        totalSeats: allChairs.length,
        inventory: ROOM_INVENTORY,
        totalComponents: builtTotal,
        setSeatOccupied,
    };
}
