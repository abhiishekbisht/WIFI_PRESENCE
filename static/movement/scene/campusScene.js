/**
 * Campus Flow 3D - Scene, Architecture, Camera Presets & Raycast Hover
 * Builds the 40x24 isometric campus layout matching rooms.csv and ap_rooms.csv.
 */

export const ZONES = [
    {
        id: "R101",
        name: "Room 101",
        apIds: ["AP_R101"],
        x0: 0, x1: 12, z0: 0, z1: 10,
        cap: 60, defaultNow: 18, defaultSeen: 40,
        dx: 6, zd: 10, zi: 9.2, zo: 10.7,
        cx: 6, cz: 5,
        floorColor: 0xebe3d3,
    },
    {
        id: "R102",
        name: "Room 102",
        apIds: ["AP_R102"],
        x0: 12, x1: 24, z0: 0, z1: 10,
        cap: 60, defaultNow: 19, defaultSeen: 45,
        dx: 18, zd: 10, zi: 9.2, zo: 10.7,
        cx: 18, cz: 5,
        floorColor: 0xebe3d3,
    },
    {
        id: "R103",
        name: "Room 103",
        apIds: ["AP_R103"],
        x0: 24, x1: 40, z0: 0, z1: 10,
        cap: 45, defaultNow: 12, defaultSeen: 30,
        dx: 32, zd: 10, zi: 9.2, zo: 10.7,
        cx: 32, cz: 5,
        floorColor: 0xebe3d3,
    },
    {
        id: "LAB1",
        name: "Lab 1",
        apIds: ["AP_LAB1_1", "AP_LAB1_2"],
        x0: 0, x1: 20, z0: 13, z1: 24,
        cap: 40, defaultNow: 13, defaultSeen: 35,
        dx: 10, zd: 13, zi: 13.8, zo: 12.3,
        cx: 10, cz: 18.5,
        floorColor: 0xdbe6ef,
    },
    {
        id: "HALL",
        name: "Hall",
        apIds: ["AP_HALL"],
        x0: 20, x1: 40, z0: 13, z1: 24,
        cap: 100, defaultNow: 27, defaultSeen: 61,
        dx: 30, zd: 13, zi: 13.8, zo: 12.3,
        cx: 30, cz: 18.5,
        floorColor: 0xdfd3d0,
    },
];

export const CORRIDOR_ZONE = {
    id: "CORR",
    name: "Corridor",
    apIds: ["AP_CORR"],
    x0: 0, x1: 40, z0: 10, z1: 13,
    cap: 0, defaultNow: 0, defaultSeen: 0,
    cx: 20, cz: 11.5,
    floorColor: 0xd4dae2,
};

export function getZoneIndexAt(x, z) {
    for (let i = 0; i < ZONES.length; i++) {
        const Z = ZONES[i];
        if (x >= Z.x0 && x < Z.x1 && z >= Z.z0 && z < Z.z1) return i;
    }
    return 5; // Corridor / Transit
}

export function createCampusScene(canvas, container) {
    const T = window.THREE;
    const renderer = new T.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = T.PCFSoftShadowMap;
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));

    const scene = new T.Scene();
    scene.background = new T.Color(0xeef2f6);

    const camera = new T.PerspectiveCamera(38, 1, 0.2, 220);

    // Soft daylight illumination matching light theme
    const hemi = new T.HemisphereLight(0xffffff, 0x94a3b8, 0.85);
    scene.add(hemi);

    const sun = new T.DirectionalLight(0xffffff, 0.65);
    sun.position.set(14, 42, 28);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    const sc = sun.shadow.camera;
    sc.left = -32;
    sc.right = 32;
    sc.top = 28;
    sc.bottom = -28;
    sc.near = 1;
    sc.far = 95;
    sun.target.position.set(20, 0, 12);
    scene.add(sun, sun.target);

    function addBox(w, h, d, x, y, z, color, cast = true) {
        const mesh = new T.Mesh(
            new T.BoxGeometry(w, h, d),
            new T.MeshStandardMaterial({ color, roughness: 0.82 })
        );
        mesh.position.set(x, y, z);
        mesh.castShadow = cast;
        mesh.receiveShadow = true;
        scene.add(mesh);
        return mesh;
    }

    // Outer campus base slab
    addBox(68, 0.16, 44, 20, -0.18, 12, 0xe2e8f0, false);

    // Zone floors & hover highlights
    const zoneFloors = [];
    const hitMeshes = [];
    const allZones = [...ZONES, CORRIDOR_ZONE];

    allZones.forEach((Z, idx) => {
        const w = Z.x1 - Z.x0;
        const d = Z.z1 - Z.z0;
        const cx = (Z.x0 + Z.x1) / 2;
        const cz = (Z.z0 + Z.z1) / 2;

        const mat = new T.MeshStandardMaterial({ color: Z.floorColor, roughness: 0.88 });
        const floor = new T.Mesh(new T.BoxGeometry(w, 0.1, d), mat);
        floor.position.set(cx, -0.05, cz);
        floor.receiveShadow = true;
        floor.userData = { zoneIndex: idx, zone: Z, baseColor: Z.floorColor };
        scene.add(floor);
        zoneFloors.push(floor);
        hitMeshes.push(floor);
    });

    // Corridor lane markings & right-side exit pad
    addBox(39.4, 0.015, 0.06, 20, 0.008, 11.5, 0x94a3b8, false);
    addBox(2.2, 0.1, 3.0, 41.1, -0.05, 11.5, 0xcbd5e1, false);
    addBox(0.15, 0.02, 2.6, 40.05, 0.01, 11.5, 0x16a34a, false);

    // Walls (height 1.55m, front wall lower 0.85m for unobstructed view)
    function addWall(x0, z0, x1, z1, h = 1.55) {
        if (Math.abs(z0 - z1) < 0.01) {
            addBox(Math.abs(x1 - x0), h, 0.24, (x0 + x1) / 2, h / 2, z0, 0xf8fafc);
        } else {
            addBox(0.24, h, Math.abs(z1 - z0), x0, h / 2, (z0 + z1) / 2, 0xf8fafc);
        }
    }

    // Perimeter & room dividers
    addWall(0, 0, 40, 0);
    addWall(0, 0, 0, 24);
    addWall(40, 0, 40, 10);
    addWall(40, 13, 40, 24);
    addWall(0, 24, 40, 24, 0.9);
    addWall(12, 0, 12, 10);
    addWall(24, 0, 24, 10);
    addWall(20, 13, 20, 24);

    // Top corridor wall with doorway gaps at x=6, x=18, x=32 (1.8m wide)
    [[0, 5.1], [6.9, 17.1], [18.9, 31.1], [32.9, 40]].forEach(([a, b]) => addWall(a, 10, b, 10));
    // Bottom corridor wall with doorway gaps at x=10, x=30 (1.8m wide)
    [[0, 9.1], [10.9, 29.1], [30.9, 40]].forEach(([a, b]) => addWall(a, 13, b, 13));

    // Door threshold markers
    ZONES.forEach((Z) => {
        addBox(1.8, 0.02, 0.28, Z.dx, 0.01, Z.zd, 0x94a3b8, false);
    });

    // Floating Zone Labels + Wi-Fi AP Beacons with pulsing rings
    const apRings = [];
    const labelSprites = allZones.map((Z, idx) => {
        const cvs = document.createElement("canvas");
        cvs.width = 320;
        cvs.height = 84;
        const tex = new T.CanvasTexture(cvs);
        const sprite = new T.Sprite(new T.SpriteMaterial({ map: tex, depthTest: false, transparent: true }));
        sprite.scale.set(6.8, 1.78, 1);
        sprite.position.set(Z.cx, idx === 4 ? 4.3 : 3.25, Z.cz);
        scene.add(sprite);

        // Render ceiling AP disc(s) matching data/ap_rooms.csv (Lab 1 has 2 APs)
        const apPositions =
            Z.id === "LAB1"
                ? [
                      [5.2, Z.cz],
                      [14.8, Z.cz],
                  ]
                : [[Z.cx, Z.cz]];

        apPositions.forEach(([ax, az]) => {
            const apDisc = new T.Mesh(
                new T.CylinderGeometry(0.24, 0.24, 0.08, 14),
                new T.MeshStandardMaterial({ color: 0x2563eb, roughness: 0.4 })
            );
            apDisc.position.set(ax, 2.5, az);
            scene.add(apDisc);

            const ring = new T.Mesh(
                new T.RingGeometry(0.7, 0.82, 32),
                new T.MeshBasicMaterial({ color: 0x3b82f6, transparent: true, opacity: 0.45, side: T.DoubleSide })
            );
            ring.rotation.x = -Math.PI / 2;
            ring.position.set(ax, 2.48, az);
            scene.add(ring);
            apRings.push(ring);
        });

        return { cvs, tex, name: Z.name, apText: Z.apIds.join(" / ") };
    });

    function updateZoneLabel(idx, countText) {
        const L = labelSprites[idx];
        if (!L) return;
        const ctx = L.cvs.getContext("2d");
        ctx.clearRect(0, 0, 320, 84);
        ctx.fillStyle = "rgba(255, 255, 255, 0.94)";
        ctx.strokeStyle = "#cbd5e1";
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.roundRect(4, 6, 312, 72, 10);
        ctx.fill();
        ctx.stroke();

        ctx.fillStyle = "#111827";
        ctx.font = "700 22px Outfit, system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(`${L.name}  ${countText}`, 160, 30);

        ctx.fillStyle = "#2563eb";
        ctx.font = "600 15px 'JetBrains Mono', monospace";
        ctx.fillText(L.apText, 160, 58);
        L.tex.needsUpdate = true;
    }

    // Orbit + Smooth Camera Presets
    const camState = {
        az: 0.52,
        el: 0.78,
        dist: 44,
        targetDist: 44,
        targetAz: 0.52,
        targetEl: 0.78,
        curTarget: new T.Vector3(20, 0, 12),
        goalTarget: new T.Vector3(20, 0, 12),
        dragging: false,
        lastX: 0,
        lastY: 0,
        hoveredZoneIdx: -1,
    };

    function setCameraPreset(preset) {
        if (preset === "overview") {
            camState.goalTarget.set(20, 0, 12);
            camState.targetDist = 44;
            camState.targetAz = 0.52;
            camState.targetEl = 0.78;
        } else if (preset === "topdown") {
            camState.goalTarget.set(20, 0, 12);
            camState.targetDist = 42;
            camState.targetAz = 0;
            camState.targetEl = 1.48;
        } else if (preset === "CORR") {
            camState.goalTarget.set(20, 0, 11.5);
            camState.targetDist = 26;
            camState.targetAz = 0.05;
            camState.targetEl = 0.85;
        } else {
            const Z = ZONES.find((z) => z.id === preset);
            if (Z) {
                camState.goalTarget.set(Z.cx, 0, Z.cz);
                camState.targetDist = Z.id === "HALL" ? 23 : Z.id === "LAB1" ? 21 : 17.5;
                camState.targetAz = 0.32;
                camState.targetEl = 0.76;
            }
        }
    }

    // Pointer orbit + raycaster hover
    const raycaster = new T.Raycaster();
    const pointerNdc = new T.Vector2(-99, -99);

    canvas.addEventListener("pointerdown", (e) => {
        camState.dragging = true;
        camState.lastX = e.clientX;
        camState.lastY = e.clientY;
        canvas.setPointerCapture(e.pointerId);
    });
    canvas.addEventListener("pointerup", () => {
        camState.dragging = false;
    });
    canvas.addEventListener("pointerleave", () => {
        camState.dragging = false;
        pointerNdc.set(-99, -99);
    });
    canvas.addEventListener("pointermove", (e) => {
        const rect = canvas.getBoundingClientRect();
        pointerNdc.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
        pointerNdc.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;

        if (!camState.dragging) return;
        const dx = e.clientX - camState.lastX;
        const dy = e.clientY - camState.lastY;
        camState.az -= dx * 0.006;
        camState.targetAz = camState.az;
        camState.el = Math.max(0.22, Math.min(1.5, camState.el + dy * 0.006));
        camState.targetEl = camState.el;
        camState.lastX = e.clientX;
        camState.lastY = e.clientY;
    });
    canvas.addEventListener(
        "wheel",
        (e) => {
            camState.targetDist = Math.max(8, Math.min(72, camState.targetDist * (1 + Math.sign(e.deltaY) * 0.09)));
            e.preventDefault();
        },
        { passive: false }
    );

    function resize() {
        const w = Math.max(200, container.clientWidth);
        const h = Math.max(260, container.clientHeight);
        renderer.setSize(w, h, false);
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
    }
    window.addEventListener("resize", resize);
    resize();

    function updateHover(onHoverChange) {
        if (pointerNdc.x < -2) {
            if (camState.hoveredZoneIdx !== -1) {
                zoneFloors[camState.hoveredZoneIdx].material.color.setHex(
                    zoneFloors[camState.hoveredZoneIdx].userData.baseColor
                );
                camState.hoveredZoneIdx = -1;
                if (onHoverChange) onHoverChange(-1, null);
            }
            return;
        }
        raycaster.setFromCamera(pointerNdc, camera);
        const hits = raycaster.intersectObjects(hitMeshes, false);
        const nextIdx = hits.length > 0 ? hits[0].object.userData.zoneIndex : -1;
        if (nextIdx !== camState.hoveredZoneIdx) {
            if (camState.hoveredZoneIdx !== -1) {
                const prev = zoneFloors[camState.hoveredZoneIdx];
                prev.material.color.setHex(prev.userData.baseColor);
            }
            camState.hoveredZoneIdx = nextIdx;
            if (nextIdx !== -1) {
                const cur = zoneFloors[nextIdx];
                cur.material.color.setHex(0xc7dcf7);
            }
            if (onHoverChange) {
                onHoverChange(nextIdx, nextIdx >= 0 ? allZones[nextIdx] : null);
            }
        }
    }

    function updateCameraAndPulse(t, followPos) {
        if (followPos) {
            camState.goalTarget.set(followPos.x, followPos.y || 0, followPos.z);
            camState.targetDist = 13;
        }
        camState.curTarget.lerp(camState.goalTarget, 0.08);
        camState.dist += (camState.targetDist - camState.dist) * 0.08;
        if (!camState.dragging) {
            camState.az += (camState.targetAz - camState.az) * 0.08;
            camState.el += (camState.targetEl - camState.el) * 0.08;
        }
        camera.position.set(
            camState.curTarget.x + Math.sin(camState.az) * Math.cos(camState.el) * camState.dist,
            Math.sin(camState.el) * camState.dist,
            camState.curTarget.z + Math.cos(camState.az) * Math.cos(camState.el) * camState.dist
        );
        camera.lookAt(camState.curTarget);

        apRings.forEach((ring, i) => {
            const u = (t * 0.55 + i * 0.27) % 1;
            ring.scale.setScalar(1 + u * 4.2);
            ring.material.opacity = 0.45 * (1 - u);
        });
    }

    function getRenderStats() {
        return {
            calls: renderer.info.render.calls,
            triangles: renderer.info.render.triangles,
        };
    }

    return {
        scene,
        renderer,
        camera,
        addBox,
        resize,
        setCameraPreset,
        updateZoneLabel,
        updateHover,
        updateCameraAndPulse,
        getRenderStats,
    };
}
