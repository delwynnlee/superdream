// Host-only frame recorder. Use the app's driver and its read-only observation API.
#include <stdio.h>
#include "GameDriver.h"

static bool dump(const char *name, const void *data, size_t size) {
    FILE *file = fopen(name, "wbx");
    if (!file) return false;
    size_t written = fwrite(data, 1, size, file);
    return fclose(file) == 0 && written == size;
}

int main(int argc, char **argv) {
    if (argc != 2 || !gameBoot(argv[1], "scratch.sav") ||
        gameWidth() != 240 || gameHeight() != 160) {
        fputs("Expected a bootable Game Boy Advance cartridge.\n", stderr);
        gameClose();
        return 1;
    }
    // Freeze the RTC at 2000-01-01 UTC. The working directory and save are disposable.
    gameSetClock(true, 946684800000LL);
    static uint8_t ram[256 * 1024];
    unsigned frame = 0, keys, warmup;
    int result = 1;
    // Skip title screens and setup inputs without storing their EWRAM or screens.
    if (scanf("%u", &warmup) != 1 || warmup > 18000) goto end;
    for (unsigned i = 0; i < warmup; ++i) {
        if (scanf("%u", &keys) != 1 || keys > 1023) goto end;
        gameStep((int)keys);
    }
    while (scanf("%u", &keys) == 1) {
        if (keys > 1023 || frame >= 4096) goto end;
        gameStep((int)keys);
        char file[32];
        snprintf(file, sizeof(file), "%06u.ram", frame);
        if (!gameReadCopy(GameWorkRAM, 0, ram, sizeof(ram)) ||
            !dump(file, ram, sizeof(ram))) goto end;
        snprintf(file, sizeof(file), "%06u.rgba", frame);
        if (!dump(file, gameVideo(), 240 * 160 * sizeof(uint32_t))) goto end;
        ++frame;
    }
    result = !(frame && feof(stdin) && !ferror(stdin));
end:
    gameClose();
    if (result) fprintf(stderr, "Could not record frame %u.\n", frame);
    return result;
}
