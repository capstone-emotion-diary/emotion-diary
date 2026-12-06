package com.capstone.emotiondiary.models;

import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.time.Duration;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.FileSystemResource;
import org.springframework.http.CacheControl;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;

@RestController
class DeviceModelController {
  // The v1 contract uses independent 64 MiB gzip parts, numbered from zero.
  private static final Map<String, Map<String, Integer>> V1_PART_COUNTS =
      Map.of(
          "identity",
          Map.of("e5-normalizer.model", 1, "e5-tokenizer.model", 1, "e5.onnx", 8, "qwen.gguf", 17),
          "generalization",
          Map.of(
              "classifier-tokenizer.json", 1,
              "classifier.onnx", 1,
              "cleaner-adapter.gguf", 1,
              "cleaner-instruction.txt", 1,
              "cleaner.gguf", 38));

  private static final Pattern PART = Pattern.compile("([a-z0-9.-]+)\\.part([0-9]{3})\\.gz");
  private final Path root;

  DeviceModelController(@Value("${ANDROID_MODEL_ASSETS_DIR:}") String directory) {
    root = directory.isBlank() ? null : Path.of(directory).toAbsolutePath().normalize();
  }

  @GetMapping("/api/device-models/v1/{group}/{part}")
  ResponseEntity<FileSystemResource> download(
      @PathVariable String group, @PathVariable String part) {
    Map<String, Integer> models = V1_PART_COUNTS.get(group);
    Matcher match = PART.matcher(part);
    if (root == null || models == null || !match.matches()) {
      return ResponseEntity.notFound().build();
    }
    int partCount = models.getOrDefault(match.group(1), 0);
    if (Integer.parseInt(match.group(2)) >= partCount) {
      return ResponseEntity.notFound().build();
    }
    Path folder = root.resolve(group);
    Path file = folder.resolve(part);
    if (Files.isSymbolicLink(folder) || !Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) {
      return ResponseEntity.notFound().build();
    }
    return ResponseEntity.ok()
        .contentType(MediaType.APPLICATION_OCTET_STREAM)
        .cacheControl(CacheControl.maxAge(Duration.ofDays(30)).cachePrivate().immutable())
        .body(new FileSystemResource(file));
  }
}
