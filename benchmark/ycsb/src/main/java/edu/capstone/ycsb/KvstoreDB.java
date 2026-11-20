package edu.capstone.ycsb;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;
import java.util.Vector;
import java.util.concurrent.atomic.AtomicInteger;
import site.ycsb.ByteIterator;
import site.ycsb.DB;
import site.ycsb.DBException;
import site.ycsb.Status;
import site.ycsb.StringByteIterator;

/** Maps the YCSB load and read phases to the Milestone 2 Coordinator API. */
public final class KvstoreDB extends DB {
  private static final ObjectMapper JSON = new ObjectMapper();
  private static final AtomicInteger ERRORS_LOGGED = new AtomicInteger();
  private static final int MAX_LOGGED_ERRORS = 10;

  private HttpClient client;
  private String baseUrl;

  @Override
  public void init() throws DBException {
    String configured = getProperties().getProperty("kvstore.url");
    if (configured == null || !configured.matches("https?://[^/]+/?")) {
      throw new DBException("Set kvstore.url to the Coordinator origin, for example http://127.0.0.1:8080");
    }
    baseUrl = configured.replaceAll("/$", "");
    client = HttpClient.newBuilder()
        .version(HttpClient.Version.HTTP_1_1)
        .connectTimeout(Duration.ofSeconds(3))
        .build();
  }

  @Override
  public Status insert(String table, String key, Map<String, ByteIterator> values) {
    ObjectNode body = JSON.createObjectNode();
    ObjectNode value = body.putObject("value");
    for (Map.Entry<String, ByteIterator> field : values.entrySet()) {
      value.put(field.getKey(), field.getValue().toString());
    }
    try {
      HttpRequest request = HttpRequest.newBuilder(recordUri(table, key))
          .timeout(Duration.ofSeconds(10))
          .header("Content-Type", "application/json")
          .PUT(HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(body)))
          .build();
      HttpResponse<String> response = client.send(request, HttpResponse.BodyHandlers.ofString());
      if (response.statusCode() == 201) {
        return Status.OK;
      }
      logError("PUT", response.statusCode(), table, key, response.body());
      return Status.ERROR;
    } catch (IOException e) {
      logError("PUT", e, table, key);
      return Status.ERROR;
    } catch (InterruptedException e) {
      Thread.currentThread().interrupt();
      return Status.ERROR;
    }
  }

  @Override
  public Status read(String table, String key, Set<String> fields, Map<String, ByteIterator> result) {
    try {
      HttpRequest request = HttpRequest.newBuilder(recordUri(table, key))
          .timeout(Duration.ofSeconds(10)).GET().build();
      HttpResponse<String> response = client.send(request, HttpResponse.BodyHandlers.ofString());
      if (response.statusCode() == 404) {
        logError("GET", response.statusCode(), table, key, response.body());
        return Status.NOT_FOUND;
      }
      if (response.statusCode() != 200) {
        logError("GET", response.statusCode(), table, key, response.body());
        return Status.ERROR;
      }
      JsonNode value = JSON.readTree(response.body()).path("value");
      if (!value.isObject()) {
        logError("GET", 200, table, key, "Record value is not a JSON object");
        return Status.ERROR;
      }
      for (Map.Entry<String, JsonNode> field : iterable(value.fields())) {
        if (fields == null || fields.contains(field.getKey())) {
          if (!field.getValue().isTextual()) {
            logError("GET", 200, table, key, "YCSB field is not a string");
            return Status.ERROR;
          }
          result.put(field.getKey(), new StringByteIterator(field.getValue().textValue()));
        }
      }
      return Status.OK;
    } catch (IOException e) {
      logError("GET", e, table, key);
      return Status.ERROR;
    } catch (InterruptedException e) {
      Thread.currentThread().interrupt();
      return Status.ERROR;
    }
  }

  private static <T> Iterable<T> iterable(java.util.Iterator<T> iterator) {
    return () -> iterator;
  }

  @Override
  public Status delete(String table, String key) {
    try {
      HttpRequest request = HttpRequest.newBuilder(recordUri(table, key))
          .timeout(Duration.ofSeconds(10)).DELETE().build();
      HttpResponse<String> response = client.send(request, HttpResponse.BodyHandlers.ofString());
      if (response.statusCode() == 204) {
        return Status.OK;
      }
      logError("DELETE", response.statusCode(), table, key, response.body());
      return Status.ERROR;
    } catch (IOException e) {
      logError("DELETE", e, table, key);
      return Status.ERROR;
    } catch (InterruptedException e) {
      Thread.currentThread().interrupt();
      return Status.ERROR;
    }
  }

  @Override
  public Status update(String table, String key, Map<String, ByteIterator> values) {
    return Status.NOT_IMPLEMENTED;
  }

  @Override
  public Status scan(String table, String startKey, int recordCount, Set<String> fields,
                     Vector<HashMap<String, ByteIterator>> result) {
    return Status.NOT_IMPLEMENTED;
  }

  private URI recordUri(String table, String key) {
    if (!table.matches("[A-Za-z][A-Za-z0-9_-]*") || !key.matches("[A-Za-z0-9_-]+")) {
      throw new IllegalArgumentException("YCSB table or key violates the API path rules");
    }
    return URI.create(baseUrl + "/tables/" + table + "/records/" + key);
  }

  private static void logError(String operation, int status, String table, String key, String body) {
    if (ERRORS_LOGGED.getAndIncrement() < MAX_LOGGED_ERRORS) {
      System.err.printf("%s %s/%s returned HTTP %d: %s%n", operation, table, key, status, body);
    }
  }

  private static void logError(String operation, Exception error, String table, String key) {
    if (ERRORS_LOGGED.getAndIncrement() < MAX_LOGGED_ERRORS) {
      System.err.printf("%s %s/%s failed: %s%n", operation, table, key, error);
    }
  }
}
